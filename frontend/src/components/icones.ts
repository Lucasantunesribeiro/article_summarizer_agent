/**
 * Ícones Material Symbols que a interface usa.
 *
 * A fonte servida pelo app (src/assets/fonts/material-symbols-outlined.woff2)
 * contém só estes ícones. Para usar um ícone novo:
 *   1. acrescente o nome aqui (o TypeScript recusa nomes fora da lista);
 *   2. rode `npm run fontes:icones` para baixar a fonte de novo;
 *   3. faça commit da lista, da fonte e do .json gerado.
 * O teste icones.test.ts falha se a lista e a fonte baixada não baterem.
 */
export const ICONES = [
  'add',
  'analytics',
  'arrow_back',
  'arrow_forward',
  'article',
  'auto_awesome',
  'autorenew',
  'cancel',
  'check',
  'check_circle',
  'chevron_left',
  'chevron_right',
  'close',
  'cloud_download',
  'dashboard',
  'data_object',
  'delete_sweep',
  'description',
  'download',
  'error',
  'history',
  'hourglass_empty',
  'info',
  'key',
  'link',
  'lock',
  'lock_reset',
  'login',
  'logout',
  'mail',
  'manage_accounts',
  'manage_search',
  'person',
  'progress_activity',
  'refresh',
  'restart_alt',
  'rocket_launch',
  'schedule',
  'settings',
  'settings_suggest',
  'shield',
  'summarize',
  'text_snippet',
  'upload_file',
  'verified_user',
  'visibility',
  'visibility_off',
  'warning',
] as const

export type IconName = (typeof ICONES)[number]
