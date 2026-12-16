import type { IconName } from './icones'

interface IconProps {
  name: IconName
  className?: string
}

/** Ícone decorativo (Material Symbols). O texto ao lado é quem dá o significado. */
export function Icon({ name, className }: IconProps) {
  return (
    <span
      aria-hidden="true"
      className={className ? `material-symbols-outlined ${className}` : 'material-symbols-outlined'}
    >
      {name}
    </span>
  )
}
