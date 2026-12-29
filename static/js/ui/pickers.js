/** Persona and model capsules in the top bar. */

import { byId } from '../dom.js';
import * as store from '../store.js';
import { openListbox } from './popover.js';

export function initPickers() {
  const personaPill = byId('persona-pill');
  const modelPill = byId('model-pill');
  const personaLabel = byId('persona-pill-label');
  const modelLabel = byId('model-pill-label');
  const personaIcon = byId('persona-pill-icon');

  const refresh = () => {
    const { persona, model } = store.selection();
    personaLabel.textContent = persona.name;
    modelLabel.textContent = model.label;
    personaIcon.setAttribute('href', `#i-${persona.id}`);
    personaPill.setAttribute('aria-label', `Persona: ${persona.name}. Ganti persona`);
    modelPill.setAttribute('aria-label', `Model: ${model.label}. Ganti model`);
  };

  personaPill.addEventListener('click', () => {
    openListbox({
      anchor: personaPill,
      title: 'Persona',
      options: store.config().personas.map((/** @type {any} */ persona) => ({
        id: persona.id,
        name: persona.name,
        blurb: persona.blurb,
        icon: persona.id,
      })),
      selectedId: store.selection().persona.id,
      onSelect: (id) => {
        store.setPersona(id);
        personaPill.focus();
      },
    });
  });

  modelPill.addEventListener('click', () => {
    openListbox({
      anchor: modelPill,
      title: 'Model',
      options: store.config().models.map((/** @type {any} */ model) => ({
        id: model.id,
        name: model.label,
        blurb: model.blurb,
        tag: model.tag,
      })),
      selectedId: store.selection().model.id,
      onSelect: (id) => {
        store.setModel(id);
        modelPill.focus();
      },
    });
  });

  store.on('selection', refresh);
  refresh();
}
