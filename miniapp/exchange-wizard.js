function exchangeWizard(mode) {
    const sell = mode === 'sell';
    const element = key => document.getElementById(mode + '-' + key);
    const panel = element('panel');
    const body = element('body');
    const back = element('back');
    const next = element('next');
    const note = element('note');
    const titles = sell ? ['Что продаёте?', 'Как получить рубли?', 'Укажите сумму', 'Проверьте расчёт', 'Куда перевести рубли?', 'Проверьте реквизиты', 'Подтвердите продажу'] : ['Что покупаете?', 'Как хотите оплатить?', 'Укажите сумму', 'Проверьте расчёт', 'Куда зачислить монеты?', 'Проверьте адрес', 'Подтвердите покупку'];
    let config, quote, order, busy = false, step = 0;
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
            if (key === 'currency') {
                draft.network = ''; draft.wallet = '';
                render();
            } else if (key === 'network') draft.wallet = '';
            else if (key === 'amount_mode') { draft.amount = ''; render(); }
        });
        body.append(caption, input);
    }

    function currencyPicker() {
        const assets = Object.keys(config.networks);
        if (!assets.includes(draft.currency)) draft.currency = assets[0];
        const picker = document.createElement('details');
        picker.className = 'asset-picker';
        const title = document.createElement('summary');
        title.textContent = 'Криптовалюта · ' + draft.currency;
        picker.append(title);
        const icons = {BTC:'₿', ETH:'♦', USDT:'₮', TON:'◈', SOL:'≋'};
        for (const asset of assets) {
            const choice = document.createElement('button');
            choice.type = 'button';
            choice.className = 'asset-choice';
            choice.setAttribute('aria-pressed', String(asset === draft.currency));
            const icon = document.createElement('span');
            icon.className = 'asset-symbol';
            icon.setAttribute('aria-hidden', 'true');
            icon.textContent = icons[asset] || asset.slice(0, 1);
            const logo = document.querySelector('#price-' + asset.toLowerCase())?.closest('.coin-card')?.querySelector('img');
            if (logo) icon.replaceChildren(logo.cloneNode());
            const name = document.createElement('strong');
            name.textContent = asset;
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
        body.append(picker);
        updateAssetRates();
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
        const count = qr ? 5 : titles.length;
        const current = qr && step === 6 ? 5 : step + 1;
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
            currencyPicker();
            field(sell ? 'Сеть отправки' : 'Сеть получения', 'network', options(config.networks[draft.currency]));
        } else if (step === 1) {
            field(sell ? 'Способ выплаты' : 'Способ оплаты', 'payment_method', sell ? Object.entries(config.payment_methods) : options(config.methods));
        } else if (step === 2) {
            field('Как указать сумму', 'amount_mode', [['fiat', sell ? 'Сколько получу в рублях' : 'Сколько заплачу'], ['crypto', sell ? 'Сколько отдам' : 'Сколько получу']]);
            field(draft.amount_mode === 'fiat' ? 'Сумма в RUB' : 'Количество ' + draft.currency, 'amount', null, '0');
            next.textContent = 'Рассчитать';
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
                const amountText = draft.amount.trim().replace(',', '.');
                const payload = {currency:draft.currency, network:draft.network, amount_mode:draft.amount_mode, amount:Number(amountText)};
                if (step === 2) {
                    if (!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(amountText) || !Number.isFinite(payload.amount) || payload.amount <= 0)
                        throw Error('Введите положительную сумму.');
                    quote = await saleRequest('/api/' + mode + '/quote', payload);
                }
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
                } else step += sell && step === 3 && draft.payment_method === 'qr' ? 3 : 1;
            }
            render();
        } catch (error) {
            if (error.status === 409) { step = 2; render(); }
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
        step = back.dataset.payment ? (sell ? 0 : 1) : sell && step === 6 && draft.payment_method === 'qr' ? 3 : Math.max(0, step - 1);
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
