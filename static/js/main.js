/** Entry point: starts the effects, loads the data, and connects the parts of the UI. */

import * as chat from './chat.js';
import { byId, h } from './dom.js';
import { startBackdrop } from './fx/backdrop.js';
import { initGlare } from './fx/glare.js';
import { attachLens, lensSupported } from './fx/lens.js';
import * as store from './store.js';
import { initComposer } from './ui/composer.js';
import { initDocuments } from './ui/documents.js';
import { initMessages } from './ui/messages.js';
import { initPickers } from './ui/pickers.js';
import { initSidebar } from './ui/sidebar.js';
import { initTheme } from './ui/theme.js';
import { toast } from './ui/toast.js';
import { initWelcome } from './ui/welcome.js';

/** @type {(() => void)[]} */
let lenses = [];
let lowPower = false;

/** On a device that cannot keep up, the costly effects go and the plain glass stays. */
function enterLowPower() {
  lowPower = true;
  document.body.classList.add('is-lite');
  for (const detach of lenses) detach();
  lenses = [];
}

const backdrop = startBackdrop(/** @type {HTMLCanvasElement} */ (byId('backdrop')), enterLowPower);
initTheme(() => backdrop?.refresh());
initGlare();

function attachLenses() {
  if (lowPower || !lensSupported()) return;
  const defs = /** @type {SVGDefsElement} */ (/** @type {unknown} */ (byId('fx-defs')));
  lenses = [
    attachLens(byId('sidebar'), defs, { bezel: 22, strength: 54, blur: 15 }),
    attachLens(byId('composer'), defs, { bezel: 18, strength: 50, blur: 13 }),
    ...['persona-pill', 'model-pill', 'sidebar-open', 'new-chat-top', 'jump'].map((id) =>
      attachLens(byId(id), defs, { bezel: 13, strength: 34, blur: 11 }),
    ),
  ];
}

/** @param {string} message */
function showFatal(message) {
  const welcome = byId('welcome');
  welcome.hidden = false;
  welcome.className = 'welcome';
  welcome.replaceChildren(
    h('h1', { class: 'greeting' }, 'RixxAI belum bisa dibuka.'),
    h(
      'div',
      { class: 'notice', role: 'alert' },
      h('p', {}, message),
      h('button', { class: 'btn', type: 'button', onclick: () => location.reload() }, 'Muat ulang'),
    ),
  );
  byId('dock').hidden = true;
  document.body.classList.add('is-ready');
}

function start() {
  /** @param {string} text */
  const sendText = (text) => {
    if (chat.isBusy()) {
      toast('Tunggu jawaban sebelumnya selesai, atau hentikan dulu.');
      return;
    }
    if (documents.hasPending()) {
      toast('Dokumen masih dibaca, jadi pertanyaan ini dijawab tanpa dokumen itu.');
    }
    const result = chat.send(text);
    if (!result) return;
    welcome.hide();
    document.title = `${result.conversation.title} · RixxAI`;
    messages.show(result.conversation, 'append');
    syncLive();
  };

  const messages = initMessages({
    onRegenerate: () => {
      const conversation = chat.regenerate();
      if (!conversation) return;
      messages.show(conversation, 'plain');
      syncLive();
    },
  });
  const welcome = initWelcome({ onSuggestion: sendText });
  const documents = initDocuments();
  const composer = initComposer({ onSend: sendText, onStop: chat.stop, onAttach: documents.upload });
  initPickers();
  initSidebar({
    onNewChat: () => {
      store.selectConversation(null);
      composer.focus();
    },
    // An answer that streams into a deleted conversation would only hold a slot.
    onBeforeDelete: (conversationId) => {
      if (chat.currentRun()?.conversationId === conversationId) chat.stop();
    },
  });

  /** Point the thread at the running answer when that answer belongs to the open conversation. */
  function syncLive() {
    const run = chat.currentRun();
    const open = store.activeConversation();
    messages.setLive(run && open && run.conversationId === open.id ? run : null);
  }

  /** @param {boolean} quick */
  const showActive = (quick) => {
    const conversation = store.activeConversation();
    document.title = conversation ? `${conversation.title} · RixxAI` : 'RixxAI';
    if (conversation && conversation.messages.length > 0) {
      welcome.hide();
      messages.show(conversation, 'swap');
    } else {
      messages.show(null);
      welcome.show({ quick });
    }
    syncLive();
  };

  store.on('active', () => showActive(true));
  store.on('storage-error', () =>
    toast('Penyimpanan browser penuh atau ditolak, jadi perubahan terakhir tidak tersimpan.', { tone: 'error' }),
  );

  chat.onChat('busy', (/** @type {boolean} */ busy) => {
    composer.setBusy(busy);
    backdrop?.setBusy(busy);
    document.body.classList.toggle('is-streaming', busy);
  });
  chat.onChat('live', (/** @type {chat.Run} */ run) => {
    if (run.conversationId === store.activeConversation()?.id) messages.updateLive(run);
  });
  chat.onChat('settled', (/** @type {{ conversationId: string, messageId: string }} */ done) => {
    if (done.conversationId === store.activeConversation()?.id) messages.settle(done.messageId);
  });
  chat.onChat('notice', (/** @type {string} */ message) => toast(message, { tone: 'error' }));

  showActive(false);
  document.body.classList.add('is-ready');
  composer.focus();
  attachLenses();
  if (!store.isPersistent()) {
    toast('Browser ini menolak penyimpanan, jadi riwayat hilang saat tab ditutup.', { duration: 7000 });
  }
}

store
  .init()
  .then(start)
  .catch((error) => {
    showFatal(error instanceof Error ? error.message : 'Terjadi galat saat memuat aplikasi.');
  });
