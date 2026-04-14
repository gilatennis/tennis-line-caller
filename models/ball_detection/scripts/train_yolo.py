#!/usr/bin/env python3
"""
Train YOLOv12s for tennis ball detection.

Uses hyperparameters from TRAINING_BEST_PRACTICES.md, tuned for:
  - Grayscale monochrome camera input (replicated to 3ch)
  - Tiny objects (tennis ball ~5-20px at 1080p)
  - Single class: tennis-ball

Usage:
  python models/ball_detection/scripts/train_yolo.py

  # Resume from checkpoint
  python models/ball_detection/scripts/train_yolo.py --resume

  # Custom settings
  python models/ball_detection/scripts/train_yolo.py \
    --dataset models/ball_detection/datasets/tennis_ball_v2/tennis_ball.yaml \
    --imgsz 1280 --epochs 150 --batch 16
"""

import argparse
import sys
from pathlib import Path

from ultralytics import YOLO


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Train YOLOv12s for tennis ball detection"
    )
    parser.add_argument(
        "--model", type=str, default="yolo12s.pt",
        help="Base model (default: yolo12s.pt — YOLOv12 small, COCO pretrained)",
    )
    parser.add_argument(
        "--dataset", type=str,
        default="models/ball_detection/datasets/tennis_ball_v2/tennis_ball.yaml",
        help="Path to dataset YAML",
    )
    parser.add_argument(
        "--imgsz", type=int, default=1280,
        help="Training image size (default: 1280 — critical for small objects)",
    )
    parser.add_argument(
        "--epochs", type=int, default=150,
        help="Training epochs (default: 150)",
    )
    parser.add_argument(
        "--batch", type=int, default=-1,
        help="Batch size (default: -1 = auto-batch based on VRAM)",
    )
    parser.add_argument(
        "--patience", type=int, default=30,
        help="Early stopping patience (default: 30)",
    )
    parser.add_argument(
        "--optimizer", type=str, default="AdamW",
        help="Optimizer (default: AdamW — good for smaller datasets)",
    )
    parser.add_argument(
        "--lr0", type=float, default=0.001,
        help="Initial learning rate (default: 0.001 for AdamW)",
    )
    parser.add_argument(
        "--project", type=str, default="runs/ball_detection",
        help="Project directory for training runs",
    )
    parser.add_argument(
        "--name", type=str, default="yolo12s_v2",
        help="Run name",
    )
    parser.add_argument(
        "--resume", action="store_true",
        help="Resume training from last checkpoint",
    )
    parser.add_argument(
        "--device", type=str, default=None,
        help="Device: cuda, cpu, 0, 0,1 (default: auto)",
    )
    args = parser.parse_args()

    # Validate dataset exists
    dataset_path = Path(args.dataset)
    if not dataset_path.exists():
        print(f"Error: Dataset YAML not found: {dataset_path}")
        print("Run create_dataset_from_labelstudio.py first.")
        return 1

    # Load model
    if args.resume:
        # Find last checkpoint
        last_ckpt = Path(args.project) / args.name / "weights" / "last.pt"
        if not last_ckpt.exists():
            print(f"Error: No checkpoint found at {last_ckpt}")
            return 1
        print(f"Resuming from {last_ckpt}")
        model = YOLO(str(last_ckpt))
    else:
        print(f"Loading base model: {args.model}")
        model = YOLO(args.model)

    # Training hyperparameters from TRAINING_BEST_PRACTICES.md
    train_args = {
        "data": str(dataset_path.resolve()),
        "imgsz": args.imgsz,
        "epochs": args.epochs,
        "batch": args.batch,
        "patience": args.patience,
        "optimizer": args.optimizer,
        "lr0": args.lr0,
        "lrf": 0.01,
        "momentum": 0.937,
        "weight_decay": 0.0005,
        "warmup_epochs": 3,
        "cos_lr": True,
        "amp": True,
        "cache": "ram",
        "project": args.project,
        "name": args.name,
        "exist_ok": True,
        "plots": True,
        "save": True,
        "resume": args.resume,
        # Augmentation — tuned for grayscale small-object detection
        "hsv_h": 0.0,       # grayscale — hue useless
        "hsv_s": 0.0,       # grayscale — saturation useless
        "hsv_v": 0.4,       # brightness jitter
        "degrees": 5.0,
        "translate": 0.1,
        "scale": 0.5,
        "fliplr": 0.5,
        "flipud": 0.0,      # court has gravity orientation
        "mosaic": 0.5,       # reduced — mosaic shrinks tiny objects
        "close_mosaic": 15,  # longer clean-finetune tail
        "mixup": 0.1,
        "copy_paste": 0.3,   # paste extra ball instances
        # Loss weights — favor box regression for tiny objects
        "box": 7.5,
        "cls": 0.5,
        "dfl": 1.5,
    }

    if args.device:
        train_args["device"] = args.device

    # Print config summary
    print()
    print("Training config:")
    print(f"  Model    : {args.model}")
    print(f"  Dataset  : {dataset_path}")
    print(f"  imgsz    : {args.imgsz}")
    print(f"  epochs   : {args.epochs}")
    print(f"  batch    : {args.batch} ({'auto' if args.batch == -1 else args.batch})")
    print(f"  optimizer: {args.optimizer} (lr0={args.lr0})")
    print(f"  patience : {args.patience}")
    print(f"  output   : {args.project}/{args.name}")
    print()

    # Train
    results = model.train(**train_args)

    # Print results
    print()
    print("=" * 50)
    print("TRAINING COMPLETE")
    print("=" * 50)

    run_dir = Path(args.project) / args.name
    best_weights = run_dir / "weights" / "best.pt"
    print(f"  Best weights: {best_weights}")
    print(f"  Run dir     : {run_dir}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
