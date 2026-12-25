/**
 * 門戶頁「讚好／留言」後端設定（由 enable-social.ps1 寫入）。
 *
 * 2026-12-26 用戶定案：舊後端已死，維持停用、唔修復、唔重開；
 * 呢個檔已經清空（supabaseUrl／anonKey = ''），門戶載入 0 第三方請求，
 * 五個 .social[data-app] 區塊保持 hidden。要恢復留言，先要另開卡決定後端方案。
 *
 * ⚠️ 呢個檔係**公開**嘅（GitHub Pages 會照樣送出）：只可以放 publishable key
 *    （sb_publishable_…）或者 legacy anon key（eyJ…）。
 *    絕對唔好放 service_role／sb_secret_…（嗰個等於資料庫管理員）。
 */
window.HUB_SOCIAL = {
  supabaseUrl: '',
  anonKey: '',
  likeTable: 'app_likes',
  likeRpc: 'like_app',
  commentTable: 'app_comments',
};