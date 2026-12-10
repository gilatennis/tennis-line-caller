import CameraGrid, { type PreviewStore } from '../components/CameraGrid'

export { createPreviewStore, type PreviewStore } from '../components/CameraGrid'

export default function Cameras(props: { take: string | null; running: boolean; previews: PreviewStore }) {
  return <section className="panel cameras"><CameraGrid {...props} /></section>
}
