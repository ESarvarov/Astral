(() => {
    const button = document.getElementById('language-toggle');
    const words = new Map(`Добрый день,|Hello,
гость|guest
Гость|Guest
Услуги|Services
Купить|Buy
Продать|Sell
Поддержка|Support
Связаться с оператором Astral|Contact Astral support
Курсы Astral|Astral rates
← На главную|← Home
Обмен|Exchange
Режим обмена|Exchange mode
Покупка криптовалюты|Buy cryptocurrency
Продажа криптовалюты|Sell cryptocurrency
Заявки|Orders
Мои заявки|My orders
Заявок пока нет|No orders yet
Главная|Home
Основное меню|Main menu
Профиль|Profile
Настройки|Settings
Чистка|Cleaning
Тестовый Swap|Test Swap
ТЕСТОВЫЙ SWAP · Не отправляйте реальные средства|TEST SWAP · Do not send real funds
Проверка AML|AML check
Адрес кошелька|Wallet address
Проверить|Check
Все|All
Активные|Active
Архив|Archive
Тема|Theme
Условия обмена|Exchange terms
О сервисе|About
Техническая поддержка|Technical support
Назад|Back
В меню|Back to menu
Далее|Continue
Что продаёте?|What are you selling?
Что покупаете?|What are you buying?
Как получить рубли?|How would you like to receive RUB?
Как хотите оплатить?|How would you like to pay?
Укажите сумму|Enter an amount
Проверьте расчёт|Review your quote
Куда перевести рубли?|Where should we send your RUB?
Куда зачислить монеты?|Where should we send your crypto?
Проверьте реквизиты|Review payment details
Проверьте адрес|Review the address
Подтвердите продажу|Confirm sale
Подтвердите покупку|Confirm purchase
Сеть отправки|Sending network
Сеть получения|Receiving network
Сеть|Network
Способ выплаты|Payout method
Способ оплаты|Payment method
Как указать сумму|Amount to enter
Сколько получу в рублях|How much RUB I receive
Сколько заплачу|How much I pay
Сколько отдам|How much I send
Сколько получу|How much I receive
Рассчитать|Get quote
Курс недоступен|Rate unavailable
Подтвердить расчёт|Confirm quote
Подтвердить адрес|Confirm address
Подтвердить реквизиты|Confirm payment details
Создать заявку|Create order
Проверить адрес|Check address
Проверить реквизиты|Check payment details
К оплате|You pay
К получению|You receive
Отдаёте|You send
К выплате|Payout
Комиссия|Fee
Минимальная выплата|Minimum payout
Реквизиты|Payment details
Адрес|Address
Завершить диалог|End chat
Завершаем диалог?|End this chat?
Да|Yes
Нет|No
Сейчас откроется чат с оператором поддержки. Начать диалог?|Open a chat with support?
Какую криптовалюту хотите отдать?|Which cryptocurrency are you sending?
Выберите сеть отправки.|Select the sending network.
Какую криптовалюту хотите получить?|Which cryptocurrency do you want to receive?
Выберите сеть получения.|Select the receiving network.
Какую сумму хотите указать?|Which amount do you want to enter?
Сумму, которую отдаю|Amount I send
Сумму, которую хочу получить|Amount I receive
Вставить тестовый адрес|Use test address
Открыть актуальный шаг|Resume current step`.split('\n').map(line => line.split('|')));
    const original = new WeakMap();
    let english = false;
    try { english = localStorage.getItem('astral-language') === 'en'; } catch {}

    function translate(value) {
        const text = value.trim();
        const match = words.get(text);
        if (match) return value.replace(text, match);
        return value.replace(/Криптовалюта · /g, 'Cryptocurrency · ')
            .replace(/Шаг (\d+) из (\d+)/g, 'Step $1 of $2')
            .replace(/Введите сумму в (.+)\./g, 'Enter the amount in $1.');
    }

    function update(node, key) {
        const value = key ? node.getAttribute(key) : node.data;
        if (!value) return;
        const entries = original.get(node) || {};
        const entry = entries[key];
        const source = entry?.shown === value ? entry.source : value;
        const shown = english ? translate(source) : source;
        entries[key] = {source, shown};
        original.set(node, entries);
        if (value !== shown) {
            if (key) node.setAttribute(key, shown);
            else node.data = shown;
        }
    }

    function render() {
        document.documentElement.lang = english ? 'en' : 'ru';
        button.textContent = english ? 'RU' : 'EN';
        button.setAttribute('aria-label', english ? 'Переключить на русский' : 'Switch to English');
        for (const root of document.querySelectorAll('.tab-stage, .bottom-nav, #astral-dialog, #support-chat')) {
            const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
            for (let node = walker.nextNode(); node; node = walker.nextNode()) {
                if (!node.parentElement.closest('#chat-messages, #user-name, #profile-name, #profile-username')) update(node, '');
            }
            update(root, 'aria-label');
            for (const el of root.querySelectorAll('[aria-label], [placeholder]')) {
                update(el, 'aria-label');
                update(el, 'placeholder');
            }
        }
    }
    const observer = new MutationObserver(refresh);
    function refresh() {
        observer.disconnect();
        render();
        observer.observe(document.body, {subtree:true, childList:true, characterData:true});
    }
    button.onclick = () => {
        english = !english;
        try { localStorage.setItem('astral-language', english ? 'en' : 'ru'); } catch {}
        refresh();
    };
    refresh();
})();
