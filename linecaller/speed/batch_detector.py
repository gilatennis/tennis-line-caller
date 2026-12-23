"""One detector call on a list of same-size images (full frames or crops).

Backends:
  torch          best.pt through ultralytics (what the pipeline uses today)
  torch-graph    the same network, its forward pass captured once as a GPU graph per input shape and
                 replayed; removes the ~5 ms of kernel-launch overhead per call. One graph per batch
                 bucket (1, 2, 4, 6, 8, 12, ... up to batch); a list is padded to the smallest bucket that
                 holds it and the padding's results dropped
  onnx-rocm      best.pt exported once to ONNX, run by onnxruntime's ROCm provider
  onnx-migraphx  the same ONNX file, run by onnxruntime's MIGraphX provider

ultralytics' own ONNX runner only offers the CUDA and CPU providers, so on ROCm it would
silently fall back to the CPU; the ONNX path here runs onnxruntime directly. The exported
model is not end-to-end: its output is (batch, 4 + classes, anchors), so the ONNX path
filters by confidence and runs NMS itself.
"""

import os
from pathlib import Path

# ultralytics' export otherwise pip-installs onnxruntime-gpu (CUDA), which overwrites the ROCm build
os.environ.setdefault("YOLO_AUTOINSTALL", "False")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from linecaller.detect.ball_detector import _resolve_device  # noqa: E402

BACKENDS = ("torch", "torch-graph", "onnx-rocm", "onnx-migraphx")
_PROVIDERS = {"onnx-rocm": "ROCMExecutionProvider", "onnx-migraphx": "MIGraphXExecutionProvider"}

Dets = list[tuple[float, float, float]]
_BUCKETS = (1, 2, 4, 6, 8, 12, 16, 24, 32)


def _pad32(n: int) -> int:
    return (n + 31) // 32 * 32


_PAD = 114 / 255.0  # ultralytics letterbox grey


def _offsets(h: int, w: int, shape: tuple[int, int]) -> tuple[int, int]:
    """Top/left padding that centres an h×w image in `shape`, as ultralytics' letterbox does.

    The model scores a ball noticeably lower with black bottom-only padding (0.46 vs 0.67)."""
    dh, dw = (shape[0] - h) / 2, (shape[1] - w) / 2
    return int(round(dh - 0.1)), int(round(dw - 0.1))


def _shift(dets: Dets, top: int, left: int) -> Dets:
    return [(x - left, y - top, c) for x, y, c in dets]


def onnx_path(model_path: str, shape: tuple[int, int], batch: int, half: bool) -> Path:
    p = Path(model_path)
    return p.with_name(f"{p.stem}_{shape[0]}x{shape[1]}_b{batch}_{'fp16' if half else 'fp32'}.onnx")


def _area_weights(n_in: int, n_out: int) -> np.ndarray:
    """(n_out, n_in) matrix: each output pixel the coverage-weighted mean of the input pixels it
    spans, as cv2.INTER_AREA shrinks."""
    s = n_in / n_out
    m = np.zeros((n_out, n_in), np.float32)
    for i in range(n_out):
        a, b = i * s, (i + 1) * s
        for j in range(int(a), min(n_in, int(np.ceil(b)))):
            m[i, j] = (min(b, j + 1) - max(a, j)) / s
    return m


class BatchDetector:
    def __init__(
        self,
        model_path: str,
        imgsz: int,
        backend: str = "torch",
        half: bool = False,
        conf: float = 0.45,
        iou: float = 0.45,
        batch: int = 1,
    ):
        if backend not in BACKENDS:
            raise ValueError(f"unknown backend {backend!r}; one of {BACKENDS}")
        self.model_path, self.imgsz, self.backend, self.half = model_path, imgsz, backend, half
        self.conf, self.iou, self.batch = conf, iou, batch
        self.device = _resolve_device("auto")
        self._session = None  # onnx: built on the first call, for that call's image shape
        self._shape = None
        if backend in ("torch", "torch-graph"):
            from ultralytics import YOLO

            self.model = YOLO(model_path)
        self._area = {}  # torch-graph resize: (h0, w0, h, w) -> (rows, cols) weight tensors
        self._graphs = {}  # torch-graph: bucket -> (graph, static input, static output), built when first needed

    # ---- public -------------------------------------------------------------------------

    def detect(self, images: list[np.ndarray], resize: tuple[int, int] | None = None) -> list[Dets]:
        """(cx, cy, conf) per detection, one list per image, in that image's pixels.

        resize=(h, w): shrink every image to h×w first (box filter, as cv2.INTER_AREA) and report in
        the shrunk image's pixels. The graph backend shrinks on the GPU; a CPU shrink of six 720p
        frames costs more than the detection it saves."""
        if not images:
            return []
        if resize is not None and self.backend != "torch-graph":
            images = [cv2.resize(im, (resize[1], resize[0]), interpolation=cv2.INTER_AREA) for im in images]
            resize = None
        if self.backend == "torch":
            return self._detect_torch(images)
        out: list[Dets] = []
        for i in range(0, len(images), self.batch):
            chunk = list(images[i : i + self.batch])
            out += self._detect_graph(chunk, resize) if self.backend == "torch-graph" else self._detect_onnx(chunk)
        return out

    def warmup(self, image_shape: tuple[int, int]) -> None:
        """Run every batch size once on blank images of this (h, w), so no graph capture, export or
        compilation happens later inside a timed region."""
        blank = np.zeros((*image_shape, 3), np.uint8)
        sizes = [b for b in _BUCKETS if b <= self.batch] if self.backend == "torch-graph" else [self.batch]
        for b in sizes:
            self.detect([blank] * b)

    @property
    def providers(self) -> list[str]:
        return self._session.get_providers() if self._session is not None else []

    # ---- torch --------------------------------------------------------------------------

    def _detect_torch(self, images):
        res = self.model(
            list(images),
            imgsz=self.imgsz,
            conf=self.conf,
            iou=self.iou,
            half=self.half,
            device=self.device,
            verbose=False,
        )
        out = []
        for r in res:
            dets = []
            if r.boxes is not None and len(r.boxes):
                xyxy = r.boxes.xyxy.cpu().numpy()
                cf = r.boxes.conf.cpu().numpy()
                dets = [(float(x1 + x2) / 2.0, float(y1 + y2) / 2.0, float(c)) for (x1, y1, x2, y2), c in zip(xyxy, cf)]
            out.append(dets)
        return out

    # ---- torch-graph --------------------------------------------------------------------

    @property
    def graph_buckets(self) -> list[int]:
        return list(self._graphs)

    def _bucket(self, n: int) -> int:
        return next((b for b in _BUCKETS if n <= b <= self.batch), self.batch)

    def _build_graph(self, shape, bucket):
        import torch

        dtype = torch.float16 if self.half else torch.float32
        net = self.model.model.to("cuda").eval()
        net = net.half() if self.half else net.float()
        x = torch.zeros((bucket, 3, *shape), device="cuda", dtype=dtype)
        with torch.inference_mode():
            side = torch.cuda.Stream()
            side.wait_stream(torch.cuda.current_stream())
            with torch.cuda.stream(side):
                for _ in range(3):
                    net(x)
            torch.cuda.current_stream().wait_stream(side)
            g = torch.cuda.CUDAGraph()
            with torch.cuda.graph(g):
                y = net(x)
        y = y[0] if isinstance(y, (list, tuple)) else y
        # The graph reads tensors the modules cache as plain attributes (the YOLO head's anchors
        # and strides). Capturing another bucket replaces them; without a reference here their
        # memory is freed and reused, and every box of this graph comes out at (0, 0).
        pinned = [v for m in net.modules() for v in vars(m).values() if torch.is_tensor(v)]
        self._graphs[bucket] = (g, x, y, pinned)
        self._shape = shape

    def _detect_graph(self, chunk, resize=None):
        import torch

        h, w = resize if resize is not None else chunk[0].shape[:2]
        shape = (_pad32(h), _pad32(w))
        if self._shape is not None and shape != self._shape:
            raise ValueError(f"image shape {shape} differs from the graph's {self._shape}")
        n = len(chunk)
        bucket = self._bucket(n)
        if bucket not in self._graphs:
            self._build_graph(shape, bucket)
        g, x, y, _ = self._graphs[bucket]
        top, left = _offsets(h, w, shape)
        with torch.inference_mode():
            u8 = torch.from_numpy(np.stack(chunk)).to("cuda", non_blocking=True)  # (n, h0, w0, 3) BGR
            if resize is None:
                img = u8.flip(-1).permute(0, 3, 1, 2).to(x.dtype) / 255.0
            else:
                h0, w0 = chunk[0].shape[:2]
                key = (h0, w0, h, w)
                if key not in self._area:
                    self._area[key] = tuple(
                        torch.from_numpy(_area_weights(a, b)).to("cuda") for a, b in ((h0, h), (w0, w))
                    )
                rows, cols = self._area[key]
                small = rows @ u8.flip(-1).permute(0, 3, 1, 2).float() @ cols.T  # (n, 3, h, w), 0..255
                img = (small.round() / 255.0).to(x.dtype)  # cv2 rounds to uint8
            x.fill_(_PAD)
            x[:n, :, top : top + h, left : left + w] = img
            g.replay()
            pred = y[:n].float().cpu().numpy()
        return [_shift(self._nms(pred[i]), top, left) for i in range(n)]

    # ---- onnx ---------------------------------------------------------------------------

    def _build(self, shape):
        import onnxruntime as ort

        path = onnx_path(self.model_path, shape, self.batch, self.half)
        if not path.exists():
            from ultralytics import YOLO

            exported = YOLO(self.model_path).export(
                format="onnx",
                imgsz=shape,
                half=self.half,
                batch=self.batch,
                dynamic=False,
                device=self.device,
                verbose=False,
            )
            Path(exported).rename(path)
        provider = _PROVIDERS[self.backend]
        if provider not in ort.get_available_providers():
            raise RuntimeError(f"{provider} not available in onnxruntime")
        session = ort.InferenceSession(str(path), providers=[provider, "CPUExecutionProvider"])
        if session.get_providers()[0] != provider:
            raise RuntimeError(f"{provider} failed to load; onnxruntime fell back to {session.get_providers()[0]}")
        self._session = session
        self._input = self._session.get_inputs()[0].name
        self._shape = shape

    def _detect_onnx(self, chunk):
        h, w = chunk[0].shape[:2]
        shape = (_pad32(h), _pad32(w))
        if self._session is None:
            self._build(shape)
        elif shape != self._shape:
            raise ValueError(f"image shape {shape} differs from the session's {self._shape}")
        n = len(chunk)
        top, left = _offsets(h, w, shape)
        x = np.full((self.batch, 3, *shape), _PAD, np.float16 if self.half else np.float32)
        for i, img in enumerate(chunk):
            x[i, :, top : top + h, left : left + w] = img[:, :, ::-1].transpose(2, 0, 1) * (1.0 / 255.0)  # BGR -> RGB, CHW
        pred = self._session.run(None, {self._input: x})[0]  # (batch, 4 + classes, anchors)
        return [_shift(self._nms(pred[i]), top, left) for i in range(n)]

    def _nms(self, p) -> Dets:
        p = p.astype(np.float32, copy=False)
        scores = p[4:].max(0)
        keep = scores >= self.conf
        if not keep.any():
            return []
        cx, cy, bw, bh = p[0, keep], p[1, keep], p[2, keep], p[3, keep]
        sc = scores[keep]
        boxes = np.stack([cx - bw / 2, cy - bh / 2, bw, bh], 1)
        idx = cv2.dnn.NMSBoxes(boxes.tolist(), sc.tolist(), self.conf, self.iou)
        return [(float(cx[i]), float(cy[i]), float(sc[i])) for i in np.array(idx).reshape(-1)]


LIVE_FRAME_SHAPE = (720, 1280)  # (h, w) of a decoded camera frame
LIVE_SETTING = "fp16graph"  # names files made with live_ball_finder; change it when its settings change


def live_ball_finder() -> "BatchDetector":
    """The detector live calling runs (and the fake live check's reference with it): the offline
    model and cut-offs, fp16, forward pass replayed as a GPU graph, a half's 3 cameras in one call
    (padded to the 4 bucket). Warmed up here so no graph capture happens while frames arrive.
    Speed bench, one side at 1280 px: 32.9 sets/s against 21 for plain fp32 torch."""
    from linecaller.detect.offline_detect import MODEL

    det = BatchDetector(str(MODEL), imgsz=1280, backend="torch-graph", half=True, batch=4)
    det.warmup(LIVE_FRAME_SHAPE)
    return det
