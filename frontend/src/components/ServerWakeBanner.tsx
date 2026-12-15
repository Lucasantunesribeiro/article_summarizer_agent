import { useSyncExternalStore } from 'react'
import { isServerWaking, subscribeServerWaking } from '../api/serverStatus'

/** Aviso fixo exibido enquanto o servidor gratuito acorda (cold start). */
export default function ServerWakeBanner() {
  const waking = useSyncExternalStore(subscribeServerWaking, isServerWaking, () => false)

  return (
    <div role="status" aria-live="polite" className="contents">
      {waking && (
        <div className="fixed inset-x-0 top-0 z-[60] flex items-center justify-center gap-2 bg-amber-100 dark:bg-amber-900/90 px-4 py-2 text-sm text-amber-900 dark:text-amber-100 shadow">
          <span aria-hidden="true" className="material-symbols-outlined text-[18px] animate-spin">
            progress_activity
          </span>
          <span>
            Acordando o servidor… a demo gratuita dorme quando fica parada e leva até 1 minuto
            para voltar.
          </span>
        </div>
      )}
    </div>
  )
}
