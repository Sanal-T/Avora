import { useEffect, useState } from 'react'

const countDuration = 900
const introDuration = 1250

export function AvoraIntro({ onFinish }: { onFinish: () => void }) {
  const [progress, setProgress] = useState(0)

  useEffect(() => {
    const start = performance.now()
    let frame: number
    const tick = (now: number) => {
      const elapsed = now - start
      const fraction = Math.min(1, Math.max(0, elapsed / countDuration))
      setProgress(Math.floor(100 * fraction * (2 - fraction)))
      if (elapsed >= introDuration) onFinish()
      else frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [onFinish])

  return (
    <div
      role="status"
      aria-label="Opening AVORA"
      className={`fixed inset-0 z-[100] grid place-items-center bg-sidebar px-6 text-sidebar-foreground transition-opacity delay-150 duration-200 ${progress === 100 ? 'opacity-0' : 'opacity-100'}`}
    >
      <div aria-hidden="true" className="w-full max-w-72">
        <div className="mb-5 flex items-center gap-3">
          <span className="grid size-8 place-items-center rounded-lg bg-primary text-sm font-bold text-primary-foreground">A</span>
          <span className="font-display text-sm font-bold tracking-[0.2em]">AVORA</span>
        </div>
        <div className="flex items-baseline font-display leading-none font-extrabold tracking-tighter tabular-nums">
          <span className="text-[clamp(4rem,17vw,8rem)]">{progress}</span>
          <span className="ml-2 text-[clamp(2rem,7vw,3.5rem)] text-primary">%</span>
        </div>
        <div className="mt-5 h-1 overflow-hidden rounded-full bg-sidebar-border">
          <div className="h-full origin-left rounded-full bg-primary" style={{ transform: `scaleX(${progress / 100})` }} />
        </div>
      </div>
    </div>
  )
}
