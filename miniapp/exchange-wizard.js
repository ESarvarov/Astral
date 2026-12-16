document.addEventListener('click', event => {
    for (const picker of document.querySelectorAll('.asset-picker[open]')) {
        if (!picker.contains(event.target)) picker.open = false;
    }
});
document.addEventListener('keydown', event => {
    const picker = event.target.closest('.asset-picker[open]');
    if (event.key === 'Escape' && picker) {
        picker.open = false;
        picker.querySelector('summary').focus();
    }
});

const paymentIcons = {
    'СБП': 'sbp',
    'Карта РФ': 'card',
    'Карта Мир': 'mir',
    'Наличные по QR-коду в банкомате': 'qr'
};

function renderPaymentChoice(element, name) {
    const label = document.createElement('span');
    label.textContent = name;
    const mark = paymentIcons[name];
    if (!mark) {
        element.replaceChildren(label);
        return;
    }
    const icon = document.createElement('span');
    icon.className = 'asset-symbol payment-icon payment-icon--' + mark;
    icon.setAttribute('aria-hidden', 'true');
    const logo = document.createElement('img');
    logo.src = '/static/payment-' + mark + (mark === 'card' ? '.png?v=3' : mark === 'qr' ? '.png' : '.svg');
    logo.alt = '';
    if (mark === 'card' || mark === 'qr') {
        const crop = document.createElement('span');
        crop.className = mark === 'card' ? 'payment-card-crop' : 'payment-qr-crop';
        crop.append(logo);
        icon.append(crop);
    } else {
        icon.append(logo);
    }
    element.replaceChildren(icon, label);
}

function exchangeWizard(mode) {
    const sell = mode === 'sell';
    const element = key => document.getElementById(mode + '-' + key);
    const panel = element('panel');
    const body = element('body');
    const back = element('back');
    const next = element('next');
    const note = element('note');
    const titles = sell ? ['Выберите криптовалюту', 'Как получить рубли?', 'Укажите сумму', 'Проверьте расчёт', 'Куда перевести рубли?', 'Проверьте реквизиты', 'Подтвердите продажу'] : ['Выберите криптовалюту', 'Способ оплаты', 'Укажите сумму', 'Проверьте расчёт', 'Куда зачислить монеты?', 'Проверьте адрес', 'Подтвердите покупку'];
    let config, quote, order, previewTimer, demoRequestId, busy = false, step = 0;
    const draft = {currency: '', network: '', payment_method: '', amount_mode: sell ? 'crypto' : 'fiat', amount: '', wallet: ''};

    function field(label, key, choices, placeholder, container = body) {
        const caption = document.createElement(choices ? 'span' : 'label');
        caption.className = 'buy-label';
        caption.textContent = label;
        const id = mode + '-' + key;
        if (choices) {
            caption.id = id + '-label';
            const picker = document.createElement('details');
            picker.id = id;
            picker.className = 'asset-picker field-picker';
            const showPaymentIcons = key === 'payment_method';
            if (showPaymentIcons) picker.classList.add('payment-picker');
            const trigger = document.createElement('summary');
            trigger.setAttribute('aria-describedby', caption.id);
            picker.append(trigger);
            if (!choices.some(([value]) => value === draft[key])) draft[key] = choices[0][0];
            const buttons = [];
            function select(index) {
                const [value, name] = choices[index];
                draft[key] = value;
                if (showPaymentIcons) renderPaymentChoice(trigger, name);
                else trigger.textContent = name;
                buttons.forEach((button, i) => button.setAttribute('aria-pressed', String(i === index)));
            }
            for (const [, name] of choices) {
                const button = document.createElement('button');
                const index = buttons.length;
                button.type = 'button';
                button.className = 'asset-choice';
                if (showPaymentIcons) renderPaymentChoice(button, name);
                else button.textContent = name;
                button.onclick = () => {
                    if (busy) return;
                    if (key === 'network' && draft[key] !== choices[index][0]) draft.wallet = '';
                    select(index);
                    picker.open = false;
                    trigger.focus();
                    note.textContent = '';
                    if (key === 'network') body.querySelector('.exchange-estimate')?.dispatchEvent(new Event('input'));
                };
                buttons.push(button);
                picker.append(button);
            }
            select(choices.findIndex(([value]) => value === draft[key]));
            container.append(caption, picker);
            return;
        }

        const input = document.createElement('input');
        input.id = id;
        caption.htmlFor = id;
        if (sell && key === 'wallet') input.maxLength = 120;
        input.placeholder = placeholder;
        input.autocomplete = 'off';
        input.spellcheck = false;
        input.value = draft[key];
        input.addEventListener('input', () => {
            draft[key] = input.value;
            note.textContent = '';
        });
        container.append(caption, input);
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

    // Network marks used in the approved design reference.
    const buyNetworkIcons = {
        trx: '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><g fill="none"><circle fill="#EF0027" cx="16" cy="16" r="16"/><path d="M21.932 9.913L7.5 7.257l7.595 19.112 10.583-12.894-3.746-3.562zm-.232 1.17l2.208 2.099-6.038 1.093 3.83-3.192zm-5.142 2.973l-6.364-5.278 10.402 1.914-4.038 3.364zm-.453.934l-1.038 8.58L9.472 9.487l6.633 5.502zm.96.455l6.687-1.21-7.67 9.343.983-8.133z" fill="#FFF"/></g></svg>',
        eth: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><g fill="none" fill-rule="evenodd"><circle cx="16" cy="16" r="16" fill="#627EEA"/><g fill="#FFF" fill-rule="nonzero"><path fill-opacity=".602" d="M16.498 4v8.87l7.497 3.35z"/><path d="M16.498 4L9 16.22l7.498-3.35z"/><path fill-opacity=".602" d="M16.498 21.968v6.027L24 17.616z"/><path d="M16.498 27.995v-6.028L9 17.616z"/><path fill-opacity=".2" d="M16.498 20.573l7.497-4.353-7.497-3.348z"/><path fill-opacity=".602" d="M9 16.22l7.498 4.353v-7.701z"/></g></g></svg>',
        bnb: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><g fill="none"><circle cx="16" cy="16" r="16" fill="#F3BA2F"/><path fill="#FFF" d="M12.116 14.404L16 10.52l3.886 3.886 2.26-2.26L16 6l-6.144 6.144 2.26 2.26zM6 16l2.26-2.26L10.52 16l-2.26 2.26L6 16zm6.116 1.596L16 21.48l3.886-3.886 2.26 2.259L16 26l-6.144-6.144-.003-.003 2.263-2.257zM21.48 16l2.26-2.26L26 16l-2.26 2.26L21.48 16zm-3.188-.002h.002V16L16 18.294l-2.291-2.29-.004-.004.004-.003.401-.402.195-.195L16 13.706l2.293 2.293z"/></g></svg>',
        sol: '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><g fill="none"><circle fill="#66F9A1" cx="16" cy="16" r="16"/><path d="M9.925 19.687a.59.59 0 01.415-.17h14.366a.29.29 0 01.207.497l-2.838 2.815a.59.59 0 01-.415.171H7.294a.291.291 0 01-.207-.498l2.838-2.815zm0-10.517A.59.59 0 0110.34 9h14.366c.261 0 .392.314.207.498l-2.838 2.815a.59.59 0 01-.415.17H7.294a.291.291 0 01-.207-.497L9.925 9.17zm12.15 5.225a.59.59 0 00-.415-.17H7.294a.291.291 0 00-.207.498l2.838 2.815c.11.109.26.17.415.17h14.366a.291.291 0 00.207-.498l-2.838-2.815z" fill="#FFF"/></g></svg>',
        avax: '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><g fill="none" fill-rule="evenodd"><circle fill="#E84142" fill-rule="nonzero" cx="16" cy="16" r="16"/><path d="M11.518 22.75H8.49c-.636 0-.95 0-1.142-.123A.77.77 0 017 22.025c-.012-.226.145-.503.46-1.055l7.472-13.193c.318-.56.48-.84.682-.944a.77.77 0 01.698 0c.203.104.364.384.682.944l1.536 2.686.008.014c.343.6.517.906.593 1.226a2.26 2.26 0 010 1.066c-.076.323-.249.63-.597 1.24l-3.926 6.95-.01.017c-.346.606-.52.913-.764 1.145a2.284 2.284 0 01-.93.54c-.319.089-.675.089-1.387.089zm7.643 0h4.336c.64 0 .962 0 1.154-.126a.768.768 0 00.348-.607c.011-.219-.142-.484-.443-1.005l-.032-.054-2.172-3.722-.025-.042c-.305-.517-.46-.778-.657-.879a.762.762 0 00-.693 0c-.2.104-.36.377-.678.925l-2.165 3.722-.007.013c-.317.548-.476.821-.464 1.046a.777.777 0 00.348.606c.188.123.51.123 1.15.123z" fill="#FFF"/></g></svg>',
        arbitrum: '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><circle cx="16" cy="16" r="16" fill="#213147"/><path fill="#FFFFFF" fill-rule="evenodd" d="M16 7.2 24.2 22.8H7.8L16 7.2zm0 3.4L11.4 19.6h9.2L16 10.6z"/></svg>'
    };

    function networkPicker(container) {
        const configured = config.networks[draft.currency] || [];
        // Sale quotes use the configured network even before deposit details are available.
        const live = sell ? configured : configured.filter(network => !config.unavailable_networks?.includes(network));
        const catalog = [...new Set([...(buyNetworkCatalog[draft.currency] || []), ...configured])];
        if (!live.includes(draft.network)) draft.network = live[0] || '';
        if (catalog.length < 2) return;
        const group = document.createElement('div');
        group.className = 'buy-network-pills';
        group.setAttribute('role', 'group');
        group.setAttribute('aria-label', sell ? 'Сеть отправки' : 'Сеть получения');
        for (const network of catalog) {
            const pill = document.createElement('button');
            pill.type = 'button';
            pill.className = 'buy-network-pill';
            const [label, iconName] = buyNetworkAppearance[network] || [network];
            if (iconName) {
                const icon = document.createElement('img');
                icon.className = 'buy-network-icon';
                icon.alt = '';
                icon.src = 'data:image/svg+xml,' + encodeURIComponent(buyNetworkIcons[iconName]);
                icon.addEventListener('error', () => icon.remove(), {once: true});
                pill.append(icon);
            }
            pill.append(label);
            pill.setAttribute('aria-pressed', String(draft.network === network));
            if (!live.includes(network)) pill.setAttribute('aria-disabled', 'true');
            pill.onclick = () => {
                if (busy) return;
                if (!live.includes(network)) {
                    const toast = document.createElement('div');
                    toast.className = 'buy-network-toast';
                    toast.setAttribute('role', 'status');
                    toast.textContent = 'Эта сеть временно недоступна';
                    document.querySelectorAll('.buy-network-toast').forEach(node => node.remove());
                    panel.append(toast);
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
        if (!draft.currency) draft.currency = assets[0];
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
                if (busy) return;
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
        if (!assets.includes(draft.currency)) {
            const status = document.createElement('p');
            status.textContent = `Операция с ${draft.currency} сейчас недоступна. Выберите другую валюту.`;
            container.append(status);
        }
    }

    const assetNames = {BTC:'Bitcoin', ETH:'Ethereum', USDT:'Tether', TON:'Toncoin', SOL:'Solana', RUB:'RUB'};
    function assetIcon(asset) {
        const icons = {BTC:'₿', ETH:'♦', USDT:'₮', RUB:'₽'};
        const localLogos = {TON:'/static/coin-ton.svg', SOL:'/static/coin-sol.png'};
        const icon = document.createElement('span');
        icon.className = 'asset-symbol';
        icon.setAttribute('aria-hidden', 'true');
        icon.textContent = icons[asset] || asset.slice(0, 1);
        if (localLogos[asset]) {
            const logo = document.createElement('img');
            logo.className = 'coin-icon-img';
            logo.src = localLogos[asset];
            logo.alt = '';
            icon.replaceChildren(logo);
            return icon;
        }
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
        const rows = sell
            ? [['Продаю', 'crypto'], ['Получаю', 'fiat']]
            : [['Покупаю', 'crypto'], ['Способ оплаты', 'fiat']];
        for (const [label, kind] of rows) {
            const row = document.createElement('div');
            row.className = 'estimate-row';
            const unit = document.createElement('div');
            unit.className = 'estimate-unit';
            const caption = document.createElement('label');
            caption.className = 'buy-label';
            caption.textContent = label;
            caption.htmlFor = mode + '-estimate-' + kind;
            const purchasePayment = !sell && kind === 'fiat';
            if (!purchasePayment) unit.append(caption);
            if (kind === 'crypto') currencyPicker(unit);
            else {
                const payment = document.createElement('div');
                payment.className = 'estimate-payment';
                if (sell) {
                    const pickerLabel = document.createElement('span');
                    field('Способ выплаты', 'payment_method', Object.entries(config.payment_methods), '', payment);
                    const caption = payment.firstElementChild;
                    pickerLabel.id = caption.id;
                    pickerLabel.className = 'sr-only';
                    pickerLabel.textContent = caption.textContent;
                    caption.replaceWith(pickerLabel);
                } else {
                    field(label, 'payment_method', config.methods.map(method => [method, method]), '', payment);
                }
                unit.append(payment);
            }
            const input = document.createElement('input');
            input.id = caption.htmlFor;
            input.inputMode = 'decimal';
            input.autocomplete = 'off';
            input.placeholder = '0.00';
            if (kind === 'fiat') input.setAttribute('aria-label', 'Сумма в RUB');
            input.value = draft.amount_mode === kind ? draft.amount : '';
            inputs[kind] = input;
            input.addEventListener('input', () => {
                draft.amount_mode = kind;
                draft.amount = input.value;
                note.textContent = '';
            });
            row.append(unit, input);
            form.append(row);
            if (kind === 'crypto') networkPicker(form);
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
                    const calculated = source === 'fiat' ? crypto : fiat;
                    opposite.value = source === 'crypto'
                        ? calculated.toFixed(2)
                        : String(Number(calculated.toPrecision(12)));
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

    function addressButton(label, action) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'detail-dismiss';
        button.textContent = label;
        button.onclick = action;
        body.append(button);
        return button;
    }

    function changeAddressNetwork() {
        draft.wallet = '';
        quote = null;
        step = 0;
        render();
        body.querySelector('.buy-network-pill, .asset-picker summary')?.focus();
    }

    async function showBuyFavorites(asset, network) {
        try {
            const {favorites} = await saleRequest('/api/account/preferences', {action:'list', asset, network});
            if (step !== 4 || draft.currency !== asset || draft.network !== network || !favorites.length) return;
            addressButton('⭐ Выбрать из избранного', () => showFavoritePicker(body, favorites, favorite => {
                if (step !== 4 || draft.currency !== asset || draft.network !== network || busy) return;
                draft.wallet = favorite.address;
                void advance();
            }));
        } catch {
            // Manual address input remains available when the favorites request fails.
        }
    }

    function render() {
        body.replaceChildren();
        note.textContent = '';
        back.hidden = step === 0 || Boolean(order);
        next.textContent = 'Далее';
        const qr = sell && draft.payment_method === 'qr';
        const count = qr ? 3 : 5;
        const current = qr && step === 6 ? 3 : Math.max(1, step - 1);
        panel.querySelector('.buy-meter span').style.width = current / count * 100 + '%';
        element('step').textContent = 'Шаг ' + current + ' из ' + count;
        element('title').textContent = order ? 'Заявка №' + order.id : titles[step];
        if (!config) { next.textContent = 'Повторить'; return; }
        if (order?.test) {
            element('title').textContent = 'Тестовая покупка';
            element('step').textContent = order.status;
            const rows = [
                ['Режим', 'ТЕСТОВАЯ ПОКУПКА. Не переводите деньги.'],
                ['Тестовая заявка', order.id.slice(0, 8)],
                ['Сумма', order.pay_amount.toFixed(2) + ' RUB'],
                ['Способ оплаты', order.payment_method],
                ['Получение', order.receive_amount + ' ' + order.currency],
                ['Сеть', order.network],
                ['Адрес', order.wallet]
            ];
            if (order.stage === 'payment') rows.push(['Тестовые реквизиты', order.details]);
            summary(rows);
            next.textContent = order.next_label || 'Новая покупка';
            return;
        }
        if (order) {
            summary(sell ? [['Статус при создании', order.status]] : [['Статус', order.status], ['Реквизиты', order.details]]);
            next.textContent = 'К заявкам';
            return;
        }
        if (step === 0) {
            calculator();
            next.textContent = 'Начать обмен';
        } else if (step === 4) {
            if (sell) {
                field('Номер карты или телефон СБП и банк', 'wallet', null, 'Введите реквизиты выплаты');
                next.textContent = 'Проверить реквизиты';
                return;
            }
            field('Адрес кошелька · ' + draft.network, 'wallet', null, 'Вставьте адрес получения');
            addressButton('Изменить сеть', changeAddressNetwork);
            void showBuyFavorites(draft.currency, draft.network);
            next.textContent = 'Проверить адрес';
        } else {
            const format = (n, digits) => n.toLocaleString('ru-RU', {maximumSignificantDigits: digits});
            const formatRub = n => n.toLocaleString(document.documentElement.lang, {minimumFractionDigits:2, maximumFractionDigits:2});
            const rows = step === 5 ? [] : sell ? [
                ['Продаю', format(quote.amount, 12) + ' ' + draft.currency], ['Получаю', formatRub(quote.total) + ' ₽'],
                ['Курс за 1 ' + draft.currency, format(quote.rate, 10) + ' ₽'], ['Комиссия', quote.commission_percent + '%'],
                ['Минимальная выплата', format(quote.minimum_payout, 12) + ' ₽'], ['Способ выплаты', config.payment_methods[draft.payment_method]]
            ] : [
                ['К оплате', formatRub(quote.fiat) + ' ₽'], ['К получению', format(quote.crypto, 12) + ' ' + draft.currency],
                ['Курс за 1 ' + draft.currency, format(quote.rate, 10) + ' ₽'], ['Способ оплаты', draft.payment_method]
            ];
            rows.push(['Сеть', draft.network]);
            if (step >= 5 && (!sell || draft.payment_method === 'card')) rows.push([sell ? 'Реквизиты' : 'Адрес', draft.wallet.trim()]);
            summary(rows);
            if (!sell && step === 5) {
                addressButton('Изменить сеть', changeAddressNetwork);
                const save = addressButton('⭐ Сохранить в избранное', async () => {
                    save.disabled = true;
                    try {
                        await saleRequest('/api/account/preferences', {
                            action:'add', asset:draft.currency, network:draft.network, address:draft.wallet.trim(),
                        });
                        note.textContent = 'Адрес сохранён в избранном.';
                    } catch (error) {
                        note.textContent = error.message;
                        save.disabled = false;
                    }
                });
            }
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
            } else if (order?.test) {
                if (order.action) {
                    order = await saleRequest('/api/buy/demo/' + order.id, {action:order.action});
                } else {
                    order = null;
                    step = 0;
                    demoRequestId = null;
                    Object.assign(draft, {wallet:'', amount:''});
                }
            } else if (order) {
                order = null; step = 0; draft.wallet = ''; draft.amount = '';
                const tab = document.querySelector('[data-nav-tab="orders"]');
                switchTab('orders', tab);
            } else {
                const payload = quotePayload();
                if (step <= 1 && !payload) throw Error('Введите положительную сумму.');
                const quoteStep = 0;
                if (step === 0 && !draft.network) throw Error('Эта сеть временно недоступна');
                if (step === quoteStep) quote = await saleRequest('/api/' + mode + '/quote', payload);
                if (step === 3 && sell && quote.total < quote.minimum_payout) throw Error('Сумма выплаты ниже минимума. Вернитесь и измените сумму.');
                if (step === 4 && sell && draft.wallet.replace(/\D/g, '').length < 10) throw Error('Введите номер карты или телефон СБП и банк.');
                if (step === 4 && !sell) {
                    if (!draft.wallet.trim()) throw Error('Введите адрес кошелька.');
                    await saleRequest('/api/buy/address', {network:draft.network, wallet:draft.wallet.trim()});
                }
                if (step === 6) {
                    if (!sell && !demoRequestId) {
                        demoRequestId = Array.from(crypto.getRandomValues(new Uint8Array(16)),
                            byte => byte.toString(16).padStart(2, '0')).join('');
                    }
                    order = await saleRequest('/api/' + mode + '/orders', sell ? {
                        ...payload, payment_method:draft.payment_method, quoted_rate:quote.rate, quoted_commission:quote.commission_percent,
                        wallet_address:draft.payment_method === 'card' ? draft.wallet.trim() : ''
                    } : {...payload, payment_method:draft.payment_method, wallet:draft.wallet, quoted_rate:quote.rate, demo_request_id:demoRequestId});
                    if (sell) showSaleDeposit(order);
                } else if (step === quoteStep) step = 3;
                else step += sell && step === 3 && draft.payment_method === 'qr' ? 3 : 1;
            }
            render();
        } catch (error) {
            if (error.status === 409) { step = 0; demoRequestId = null; render(); }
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
        demoRequestId = null;
        if (back.dataset.payment) step = 0;
        else if (sell && step === 6 && draft.payment_method === 'qr') step = 3;
        else if (step === 3) step = 0;
        else step = Math.max(0, step - 1);
        delete back.dataset.payment;
        back.textContent = 'Назад';
        render();
    };
    next.onclick = advance;
    return currency => {
        if (currency && !order) {
            if (draft.currency !== currency) {
                Object.assign(draft, {currency, network: '', amount: '', wallet: ''});
                quote = null;
            }
            step = 0;
            if (config && !busy) render();
        }
        if (!config && !busy) { render(); void advance(); }
    };
}
const startBuy = exchangeWizard('buy');
const startSell = exchangeWizard('sell');
