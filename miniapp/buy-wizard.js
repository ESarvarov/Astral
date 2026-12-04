const startBuy = (() => {
    const panel = document.getElementById('buy-panel');
    const body = document.getElementById('buy-body');
    const back = document.getElementById('buy-back');
    const next = document.getElementById('buy-next');
    const note = document.getElementById('buy-note');
    const titles = ['Что покупаете?', 'Как хотите оплатить?', 'Укажите сумму', 'Проверьте расчёт', 'Куда зачислить монеты?', 'Проверьте адрес', 'Подтвердите покупку'];
    let config, quote, order, busy = false, step = 0;
    const draft = {currency: '', network: '', payment_method: '', amount_mode: 'fiat', amount: '', wallet: ''};

    function field(label, key, choices, placeholder) {
        const input = document.createElement(choices ? 'select' : 'input');
        const caption = document.createElement('label');
        caption.className = 'buy-label';
        caption.textContent = label;
        input.id = 'buy-' + key;
        caption.htmlFor = input.id;
        if (choices) {
            for (const [value, text] of choices) input.add(new Option(text, value));
            if (!choices.some(([v]) => v === draft[key])) draft[key] = choices[0][0];
        } else {
            input.placeholder = placeholder;
            input.inputMode = key === 'amount' ? 'decimal' : 'text';
            input.autocomplete = 'off';
            input.spellcheck = false;
        }
        input.value = draft[key];
        input.addEventListener(choices ? 'change' : 'input', () => {
            draft[key] = input.value;
            note.textContent = '';
            if (key === 'currency') {
                draft.network = ''; draft.wallet = '';
                render();
            } else if (key === 'network') draft.wallet = '';
            else if (key === 'amount_mode') { draft.amount = ''; render(); }
        });
        body.append(caption, input);
    }

    function summary(rows) {
        const list = document.createElement('dl');
        list.className = 'buy-summary';
        for (const [name, value] of rows) {
            const term = document.createElement('dt'), description = document.createElement('dd');
            term.className = 'buy-label';
            term.textContent = name;
            description.textContent = value;
            list.append(term, description);
        }
        body.append(list);
    }

    function render() {
        body.replaceChildren();
        note.textContent = '';
        back.hidden = step === 0 || Boolean(order);
        next.textContent = 'Далее';
        panel.querySelector('.buy-meter span').style.width = (step + 1) / titles.length * 100 + '%';
        document.getElementById('buy-step').textContent = 'Шаг ' + (step + 1) + ' из ' + titles.length;
        document.getElementById('buy-title').textContent = order ? 'Заявка №' + order.id : titles[step];
        if (!config) { next.textContent = 'Повторить'; return; }
        if (order) {
            summary([['Статус', order.status], ['Реквизиты', order.details]]);
            next.textContent = 'К заявкам';
            return;
        }
        const options = values => values.map(v => [v, v]);
        if (step === 0) {
            field('Криптовалюта', 'currency', options(Object.keys(config.networks)));
            field('Сеть получения', 'network', options(config.networks[draft.currency]));
        } else if (step === 1) {
            field('Способ оплаты', 'payment_method', options(config.methods));
        } else if (step === 2) {
            field('Как указать сумму', 'amount_mode', [['fiat', 'Сколько заплачу'], ['crypto', 'Сколько получу']]);
            field(draft.amount_mode === 'fiat' ? 'Сумма в RUB' : 'Количество ' + draft.currency, 'amount', null, '0');
            next.textContent = 'Рассчитать';
        } else if (step === 4) {
            field('Адрес кошелька · ' + draft.network, 'wallet', null, 'Вставьте адрес получения');
            next.textContent = 'Проверить адрес';
        } else {
            const format = (n, digits) => n.toLocaleString('ru-RU', {maximumSignificantDigits: digits});
            const rows = step === 5 ? [] : [
                ['К оплате', format(quote.fiat, 12) + ' ₽'], ['К получению', format(quote.crypto, 12) + ' ' + draft.currency],
                ['Курс за 1 ' + draft.currency, format(quote.rate, 10) + ' ₽'], ['Способ оплаты', draft.payment_method]
            ];
            rows.push(['Сеть', draft.network]);
            if (step >= 5) rows.push(['Адрес', draft.wallet.trim()]);
            summary(rows);
            next.textContent = step === 3 ? 'Подтвердить расчёт' : step === 5 ? 'Подтвердить адрес' : 'Создать заявку';
        }
    }

    async function advance() {
        if (busy) return;
        busy = true;
        panel.querySelectorAll('button, input, select').forEach(el => el.disabled = true);
        note.textContent = '';
        try {
            if (!config) {
                note.textContent = 'Загружаем направления…';
                const response = await fetch('/api/config', {cache:'no-store'});
                if (!response.ok) throw Error();
                const data = (await response.json()).buy;
                if (!Object.keys(data?.networks || {}).length || !data.methods?.length) throw Error();
                config = data;
            } else if (order) {
                order = null; step = 0; draft.wallet = ''; draft.amount = '';
                const tab = document.querySelector('[data-nav-tab="orders"]');
                switchTab('orders', tab);
            } else {
                const amountText = draft.amount.trim().replace(',', '.');
                const payload = {...draft, amount:Number(amountText)};
                if (step === 2) {
                    if (!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(amountText) || !Number.isFinite(payload.amount) || payload.amount <= 0)
                        throw Error('Введите положительную сумму.');
                    quote = await saleRequest('/api/buy/quote', payload);
                }
                if (step === 4) {
                    if (!draft.wallet.trim()) throw Error('Введите адрес кошелька.');
                    await saleRequest('/api/buy/address', {network:draft.network, wallet:draft.wallet.trim()});
                }
                if (step === 6) {
                    order = await saleRequest('/api/buy/orders', {...payload, quoted_rate:quote.rate});
                } else step++;
            }
            render();
        } catch (error) {
            if (error.status === 409) { step = 2; render(); }
            note.textContent = error.message && error.message !== 'Failed to fetch' ? error.message : 'Не удалось получить данные. Попробуйте ещё раз.';
            if (!config) next.textContent = 'Повторить';
            if (step === 6 && error.status === 503) {
                back.textContent = 'Изменить способ оплаты';
                back.dataset.payment = 'true';
            }
        } finally {
            busy = false;
            panel.querySelectorAll('button, input, select').forEach(el => el.disabled = false);
        }
    }
    back.onclick = () => {
        if (busy) return;
        step = back.dataset.payment ? 1 : Math.max(0, step - 1);
        delete back.dataset.payment;
        back.textContent = 'Назад';
        render();
    };
    next.onclick = advance;
    return () => {
        if (!config && !busy) { render(); void advance(); }
    };
})();
