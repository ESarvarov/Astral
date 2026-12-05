function exchangeWizard(mode) {
    const sell = mode === 'sell';
    const element = key => document.getElementById(mode + '-' + key);
    const panel = element('panel');
    const body = element('body');
    const back = element('back');
    const next = element('next');
    const note = element('note');
    const titles = sell ? ['Что продаёте?', 'Как получить рубли?', 'Укажите сумму', 'Проверьте расчёт', 'Куда перевести рубли?', 'Проверьте реквизиты', 'Подтвердите продажу'] : ['Выберите криптовалюту', 'Способ оплаты', 'Укажите сумму', 'Проверьте расчёт', 'Куда зачислить монеты?', 'Проверьте адрес', 'Подтвердите покупку'];
    let config, quote, order, previewTimer, busy = false, step = 0;
    const draft = {currency: '', network: '', payment_method: '', amount_mode: sell ? 'crypto' : 'fiat', amount: '', wallet: ''};

    function field(label, key, choices, placeholder) {
        const input = document.createElement(choices ? 'select' : 'input');
        if (sell && key === 'wallet') input.maxLength = 120;
        const caption = document.createElement('label');
        caption.className = 'buy-label';
        caption.textContent = label;
        input.id = mode + '-' + key;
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
            if (key === 'network') {
                draft.wallet = '';
                body.querySelector('.exchange-estimate')?.dispatchEvent(new Event('input'));
            }
        });
        body.append(caption, input);
    }

    // Display compatible routes without claiming that an unconfigured route can process orders.
    const buyNetworkCatalog = {
        BTC: ['Bitcoin'],
        ETH: ['ERC20', 'Arbitrum', 'Optimism', 'Base'],
        USDT: ['TRC20', 'ERC20', 'BEP20', 'Solana', 'Avalanche C-Chain', 'Arbitrum', 'Polygon', 'TON'],
        TON: ['TON'],
        SOL: ['Solana']
    };
    const buyNetworkAppearance = {
        TRC20: ['TRC20', 'trx'],
        ERC20: ['ERC20', 'eth'],
        BEP20: ['BSC', 'bnb'],
        Solana: ['SOL', 'sol'],
        'Avalanche C-Chain': ['AVAX', 'avax'],
        Arbitrum: ['ARB', 'arbitrum']
    };

    function buyNetworkPicker(container) {
        const live = config.networks[draft.currency] || [];
        const catalog = [...new Set([...(buyNetworkCatalog[draft.currency] || []), ...live])];
        if (!live.includes(draft.network)) draft.network = live[0] || '';
        if (catalog.length < 2) return;
        const group = document.createElement('div');
        group.className = 'buy-network-pills';
        group.setAttribute('role', 'group');
        group.setAttribute('aria-label', 'Сеть получения');
        for (const network of catalog) {
            const pill = document.createElement('button');
            pill.type = 'button';
            pill.className = 'buy-network-pill';
            const [label, iconName] = buyNetworkAppearance[network] || [network];
            if (iconName) {
                const icon = document.createElement('img');
                icon.className = 'buy-network-icon';
                icon.alt = '';
                icon.src = 'https://swap.lc/images/crypto/' + iconName + '.svg?v=20261114';
                icon.referrerPolicy = 'no-referrer';
                icon.addEventListener('error', () => icon.remove(), {once: true});
                pill.append(icon);
            }
            pill.append(label);
            pill.setAttribute('aria-pressed', String(draft.network === network));
            pill.onclick = () => {
                if (!live.includes(network)) {
                    const toast = document.createElement('div');
                    toast.className = 'buy-network-toast';
                    toast.setAttribute('role', 'status');
                    toast.textContent = 'Эта сеть временно недоступна';
                    document.querySelectorAll('.buy-network-toast').forEach(node => node.remove());
                    document.body.append(toast);
                    setTimeout(() => toast.remove(), 2800);
                    return;
                }
                if (draft.network !== network) {
                    draft.network = network;
                    draft.wallet = '';
                    render();
                }
            };
            group.append(pill);
        }
        container.append(group);
    }

    function currencyPicker(container) {
        const assets = Object.keys(config.networks);
        if (!assets.includes(draft.currency)) draft.currency = assets[0];
        const picker = document.createElement('details');
        picker.className = 'asset-picker';
        const title = document.createElement('summary');
        const selected = document.createElement('span');
        selected.textContent = assetNames[draft.currency] || draft.currency;
        title.append(assetIcon(draft.currency), selected);
        picker.append(title);
        for (const asset of assets) {
            const choice = document.createElement('button');
            choice.type = 'button';
            choice.className = 'asset-choice';
            choice.setAttribute('aria-pressed', String(asset === draft.currency));
            const icon = assetIcon(asset);
            const name = document.createElement('strong');
            name.textContent = assetNames[asset] || asset;
            const rate = document.createElement('span');
            rate.className = 'asset-rate';
            rate.dataset.assetRate = asset;
            choice.append(icon, name, rate);
            choice.onclick = () => {
                if (draft.currency !== asset) {
                    draft.currency = asset;
                    draft.network = '';
                    draft.wallet = '';
                }
                render();
                body.querySelector('summary').focus();
            };
            picker.append(choice);
        }
        container.append(picker);
    }

    const assetNames = {BTC:'Bitcoin', ETH:'Ethereum', USDT:'Tether', TON:'Toncoin', SOL:'Solana', RUB:'RUB'};
    function assetIcon(asset) {
        const icons = {BTC:'₿', ETH:'♦', USDT:'₮', TON:'◈', SOL:'≋', RUB:'₽'};
        const icon = document.createElement('span');
        icon.className = 'asset-symbol';
        icon.setAttribute('aria-hidden', 'true');
        icon.textContent = icons[asset] || asset.slice(0, 1);
        const logo = document.querySelector('#price-' + asset.toLowerCase())?.closest('.coin-card')?.querySelector('img');
        if (logo) icon.replaceChildren(logo.cloneNode());
        return icon;
    }

    function quotePayload() {
        const amountText = draft.amount.trim().replace(',', '.');
        const amount = Number(amountText);
        if (!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(amountText) || !Number.isFinite(amount) || amount <= 0) return null;
        return {currency:draft.currency, network:draft.network, amount_mode:draft.amount_mode, amount};
    }

    function calculator() {
        const form = document.createElement('div');
        form.className = 'exchange-estimate';
        const inputs = {};
        for (const [label, kind] of [['Отдаёте', sell ? 'crypto' : 'fiat'], ['Получаете', sell ? 'fiat' : 'crypto']]) {
            const row = document.createElement('div');
            row.className = 'estimate-row';
            const unit = document.createElement('div');
            unit.className = 'estimate-unit';
            const caption = document.createElement('label');
            caption.className = 'buy-label';
            caption.textContent = label;
            caption.htmlFor = mode + '-estimate-' + kind;
            unit.append(caption);
            if (kind === 'crypto') currencyPicker(unit);
            else unit.append(assetIcon('RUB'), 'RUB');
            const input = document.createElement('input');
            input.id = caption.htmlFor;
            input.inputMode = 'decimal';
            input.autocomplete = 'off';
            input.placeholder = '0.00';
            input.value = draft.amount_mode === kind ? draft.amount : '';
            inputs[kind] = input;
            input.addEventListener('input', () => {
                draft.amount_mode = kind;
                draft.amount = input.value;
                note.textContent = '';
            });
            row.append(unit, input);
            form.append(row);
            if (!sell && kind === 'crypto') buyNetworkPicker(form);
        }
        const metrics = document.createElement('div');
        metrics.className = 'estimate-metrics';
        const rate = document.createElement('strong');
        const fee = document.createElement('strong');
        metrics.append('Обменный курс', rate, 'Комиссия', fee);
        form.append(metrics);
        body.append(form);
        updateAssetRates();

        let revision = 0;
        function preview() {
            clearTimeout(previewTimer);
            const current = ++revision;
            const source = draft.amount_mode;
            const opposite = inputs[source === 'fiat' ? 'crypto' : 'fiat'];
            opposite.value = '';
            rate.textContent = '—';
            fee.textContent = '—';
            const payload = quotePayload();
            if (!payload || !payload.network) return;
            previewTimer = setTimeout(async () => {
                try {
                    const estimate = await saleRequest('/api/' + mode + '/quote', payload);
                    if (current !== revision || !form.isConnected) return;
                    const fiat = sell ? estimate.total : estimate.fiat;
                    const crypto = sell ? estimate.amount : estimate.crypto;
                    opposite.value = String(Number((source === 'fiat' ? crypto : fiat).toPrecision(12)));
                    rate.textContent = '1 ' + payload.currency + ' ≈ ' + estimate.rate.toLocaleString(document.documentElement.lang, {maximumFractionDigits: 6}) + ' ₽';
                    if (sell) fee.textContent = estimate.commission_percent + '%';
                } catch {
                    if (current === revision && form.isConnected) rate.textContent = 'Курс недоступен';
                }
            }, 300);
        }
        form.addEventListener('input', preview);
        // Wait until render has initialized the network selector.
        queueMicrotask(() => { if (form.isConnected) preview(); });
    }

    function updateAssetRates() {
        for (const label of body.querySelectorAll('[data-asset-rate]')) {
            const rate = currentRates[label.dataset.assetRate] / currentRates.RUB;
            label.textContent = Number.isFinite(rate) && rate > 0
                ? rate.toLocaleString('ru-RU', {maximumFractionDigits:2}) + ' ₽'
                : 'Курс недоступен';
        }
    }
    document.addEventListener('astral-rates', updateAssetRates);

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
        const qr = sell && draft.payment_method === 'qr';
        const count = sell ? (qr ? 4 : titles.length - 1) : 5;
        const current = sell ? (step === 6 && qr ? 4 : step + (step < 2 ? 1 : 0)) : Math.max(1, step - 1);
        panel.querySelector('.buy-meter span').style.width = current / count * 100 + '%';
        element('step').textContent = 'Шаг ' + current + ' из ' + count;
        element('title').textContent = order ? 'Заявка №' + order.id : titles[step];
        if (!config) { next.textContent = 'Повторить'; return; }
        if (order) {
            summary(sell ? [['Статус при создании', order.status]] : [['Статус', order.status], ['Реквизиты', order.details]]);
            next.textContent = 'К заявкам';
            return;
        }
        const options = values => values.map(v => [v, v]);
        if (step === 0) {
            calculator();
            next.textContent = 'Начать обмен';
            if (sell) field('Сеть отправки', 'network', options(config.networks[draft.currency]));
            else field('Способ оплаты', 'payment_method', options(config.methods));
        } else if (step === 1) {
            field('Способ выплаты', 'payment_method', Object.entries(config.payment_methods));
        } else if (step === 4) {
            if (sell) {
                field('Номер карты или телефон СБП и банк', 'wallet', null, 'Введите реквизиты выплаты');
                next.textContent = 'Проверить реквизиты';
                return;
            }
            field('Адрес кошелька · ' + draft.network, 'wallet', null, 'Вставьте адрес получения');
            next.textContent = 'Проверить адрес';
        } else {
            const format = (n, digits) => n.toLocaleString('ru-RU', {maximumSignificantDigits: digits});
            const rows = step === 5 ? [] : sell ? [
                ['Отдаёте', format(quote.amount, 12) + ' ' + draft.currency], ['К выплате', format(quote.total, 12) + ' ₽'],
                ['Курс за 1 ' + draft.currency, format(quote.rate, 10) + ' ₽'], ['Комиссия', quote.commission_percent + '%'],
                ['Минимальная выплата', format(quote.minimum_payout, 12) + ' ₽'], ['Способ выплаты', config.payment_methods[draft.payment_method]]
            ] : [
                ['К оплате', format(quote.fiat, 12) + ' ₽'], ['К получению', format(quote.crypto, 12) + ' ' + draft.currency],
                ['Курс за 1 ' + draft.currency, format(quote.rate, 10) + ' ₽'], ['Способ оплаты', draft.payment_method]
            ];
            rows.push(['Сеть', draft.network]);
            if (step >= 5 && (!sell || draft.payment_method === 'card')) rows.push([sell ? 'Реквизиты' : 'Адрес', draft.wallet.trim()]);
            summary(rows);
            next.textContent = step === 3 ? 'Подтвердить расчёт' : step === 5 ? (sell ? 'Подтвердить реквизиты' : 'Подтвердить адрес') : 'Создать заявку';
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
                const configData = await response.json();
                const data = sell && configData.sale ? {...configData.sale,
                    networks:Object.fromEntries(Object.entries(configData.sale.networks).map(([asset, nets]) => [asset, nets.map(net => net.name)])),
                    methods:Object.keys(configData.sale.payment_methods)
                } : configData.buy;
                if (sell && !configData.sale) throw Error();
                if (!Object.keys(data?.networks || {}).length || !data.methods?.length) throw Error();
                config = data;
            } else if (order) {
                order = null; step = 0; draft.wallet = ''; draft.amount = '';
                const tab = document.querySelector('[data-nav-tab="orders"]');
                switchTab('orders', tab);
            } else {
                const payload = quotePayload();
                if (step <= 1 && !payload) throw Error('Введите положительную сумму.');
                const quoteStep = sell ? 1 : 0;
                if (step === quoteStep) quote = await saleRequest('/api/' + mode + '/quote', payload);
                if (step === 3 && sell && quote.total < quote.minimum_payout) throw Error('Сумма выплаты ниже минимума. Вернитесь и измените сумму.');
                if (step === 4 && sell && draft.wallet.replace(/\D/g, '').length < 10) throw Error('Введите номер карты или телефон СБП и банк.');
                if (step === 4 && !sell) {
                    if (!draft.wallet.trim()) throw Error('Введите адрес кошелька.');
                    await saleRequest('/api/buy/address', {network:draft.network, wallet:draft.wallet.trim()});
                }
                if (step === 6) {
                    order = await saleRequest('/api/' + mode + '/orders', sell ? {
                        ...payload, payment_method:draft.payment_method, quoted_rate:quote.rate, quoted_commission:quote.commission_percent,
                        wallet_address:draft.payment_method === 'card' ? draft.wallet.trim() : ''
                    } : {...payload, payment_method:draft.payment_method, wallet:draft.wallet, quoted_rate:quote.rate});
                    if (sell) showSaleDeposit(order);
                } else if (step === quoteStep) step = 3;
                else step += sell && step === 3 && draft.payment_method === 'qr' ? 3 : 1;
            }
            render();
        } catch (error) {
            if (error.status === 409) { step = 0; render(); }
            note.textContent = error.message && error.message !== 'Failed to fetch' ? error.message : 'Не удалось получить данные. Попробуйте ещё раз.';
            if (!config) next.textContent = 'Повторить';
            if (step === 6 && error.status === 503) {
                back.textContent = sell ? 'Изменить сеть' : 'Изменить способ оплаты';
                back.dataset.payment = 'true';
            }
        } finally {
            busy = false;
            panel.querySelectorAll('button, input, select').forEach(el => el.disabled = false);
        }
    }
    back.onclick = () => {
        if (busy) return;
        if (back.dataset.payment) step = 0;
        else if (sell && step === 6 && draft.payment_method === 'qr') step = 3;
        else if (step === 3) step = sell ? 1 : 0;
        else step = Math.max(0, step - 1);
        delete back.dataset.payment;
        back.textContent = 'Назад';
        render();
    };
    next.onclick = advance;
    return () => {
        if (!config && !busy) { render(); void advance(); }
    };
}
const startBuy = exchangeWizard('buy');
const startSell = exchangeWizard('sell');
