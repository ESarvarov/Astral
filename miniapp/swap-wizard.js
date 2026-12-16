const startSwap = (() => {
    const panel = document.getElementById('swap-panel');
    const title = document.getElementById('swap-title');
    const description = document.getElementById('swap-description');
    const controls = document.getElementById('swap-controls');
    const note = document.getElementById('swap-note');
    const stages = ['mode','amount','quote','address','verify','final','deposit','checking','processing','completed'];
    let screen, busy = false;

    function button(label, fn, primary) {
        const el = document.createElement('button');
        el.type = 'button';
        el.className = primary ? 'btn' : 'detail-dismiss';
        el.textContent = label;
        el.onclick = fn;
        controls.append(el);
    }

    function render() {
        const [heading, ...lines] = screen.text.split('\n');
        title.textContent = heading;
        description.textContent = lines.join('\n');
        note.textContent = screen.note || '';
        controls.replaceChildren();
        const stage = screen.stage;
        const progress = stage === 'route' ? screen.depth + 1 : stage === 'manual' || stage === 'tx_hash' ? 12 : 5 + stages.indexOf(stage);
        panel.querySelector('.buy-meter span').style.width = Math.min(100, progress / 14 * 100) + '%';
        if (['amount','address','tx_hash'].includes(stage)) {
            const input = document.createElement('input');
            input.setAttribute('aria-label', heading);
            input.maxLength = 128;
            input.inputMode = stage === 'amount' ? 'decimal' : 'text';
            input.autocomplete = 'off';
            input.placeholder = stage === 'amount' ? '0' : stage === 'tx_hash' ? '64 символа (0–9, A–F)' : screen.example;
            controls.append(input);
            if (screen.example) button('Вставить тестовый адрес', () => { input.value = screen.example; });
            if (stage === 'address' && screen.favorites?.length) {
                button('⭐ Выбрать из избранного', () => showFavoritePicker(controls, screen.favorites,
                    entry => send('favorite', String(entry.id))));
            }
            const submit = () => send('enter', input.value);
            button('Далее', submit, true);
            input.onkeydown = e => { if (e.key === 'Enter') submit(); };
        }
        for (const [label, action] of screen.actions) {
            button(label, () => {
                if (action === 'menu' || (action === 'back' && stage === 'route' && !screen.depth)) goHome();
                else send(action);
            }, action === 'confirm' || action.startsWith('pick') || action === 'sent');
        }
    }

    async function send(action, value = '') {
        if (busy) return;
        busy = true;
        panel.setAttribute('aria-busy','true');
        controls.querySelectorAll('input,button').forEach(el => el.disabled = true);
        note.textContent = 'Загружаем…';
        try {
            screen = await saleRequest('/api/swap/step', {action, value, revision:screen?.revision || ''});
            render();
        } catch (error) {
            if (error.status === 409 || !screen) {
                controls.replaceChildren();
                button('Открыть актуальный шаг', () => send('open'), true);
            }
            note.textContent = error.message;
        } finally {
            busy = false;
            controls.querySelectorAll('input,button').forEach(el => el.disabled = false);
            panel.removeAttribute('aria-busy');
        }
    }
    const selected = document.getElementById('swap-selected-currency');
    return currency => {
        if (busy) return;
        selected.hidden = !currency;
        if (!currency) return send('open');
        selected.textContent = `Криптовалюта отправки: ${currency}`;
        title.textContent = 'Swap';
        description.textContent = 'Для этой валюты Swap недоступен. Сейчас можно попробовать тестовый Swap.';
        note.textContent = '';
        controls.replaceChildren();
        button('Открыть тестовый Swap', () => {
            selected.hidden = true;
            send('open');
        }, true);
    };
})();
