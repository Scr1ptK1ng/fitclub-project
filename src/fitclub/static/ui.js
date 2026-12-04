/**
 * FitClub клиенттік прогрессивті жақсарту скрипті.
 * Inline оқиға өңдегіштерінсіз CSP-үйлесімді форма валидациясы,
 * ARIA синхронизациясы, сақина-индикатор және жылдам пресеттер.
 */
(() => {
  'use strict';

  const FIELD_SELECTOR = 'input, select, textarea';

  // --- 1. Қате сипаттамасын ARIA арқылы байланыстыру және live-хабарлау ---
  const linkError = (el, shown) => {
    const errorId = el.dataset?.error;
    if (!errorId) return;
    const ids = (el.getAttribute('aria-describedby') || '')
      .split(/\s+/)
      .filter((id) => id && id !== errorId);
    if (shown) ids.push(errorId);
    if (ids.length) el.setAttribute('aria-describedby', ids.join(' '));
    else el.removeAttribute('aria-describedby');
  };

  const announcer = document.createElement('div');
  announcer.setAttribute('aria-live', 'polite');
  announcer.classList.add('visually-hidden');
  document.body.append(announcer);

  let announceTimer;
  let announcedField;

  const spokenText = (node) => {
    const copy = node.cloneNode(true);
    copy.querySelectorAll('[aria-hidden="true"]').forEach((n) => n.remove());
    copy
      .querySelectorAll('[role="img"][aria-label]')
      .forEach((n) => n.replaceWith(`${n.getAttribute('aria-label')}: `));
    return copy.textContent.replace(/\s+/g, ' ').trim();
  };

  const announceError = (el) => {
    const error = el.dataset?.error ? document.getElementById(el.dataset.error) : null;
    if (!error) return;
    const labelNode = el.labels?.[0] || el.closest('label');
    const label = labelNode ? `${spokenText(labelNode)}: ` : '';
    clearTimeout(announceTimer);
    announcer.textContent = '';
    announcedField = el;
    announceTimer = setTimeout(() => {
      announcer.textContent = label + spokenText(error);
    }, 500);
  };

  // --- 2. :user-invalid және :has() фоллбэктері ---
  const dirtyState = new WeakMap();
  const supportsUserInvalid = CSS.supports('selector(:user-invalid)');
  const supportsHas = CSS.supports('selector(:has(a))');

  const syncSectionErrorFallback = (el) => {
    if (supportsHas) return;
    const section = el.closest?.('.form-section');
    if (!section) return;
    const hasError = section.querySelector(':is(:user-invalid, .user-invalid-fallback)');
    section.classList.toggle('has-error-fallback', Boolean(hasError));
  };

  const flagged = new WeakSet();
  const announced = new WeakSet();

  const syncAria = (el, announce = false) => {
    if (!el?.matches?.(FIELD_SELECTOR)) return;
    const invalid = supportsUserInvalid
      ? el.matches(':user-invalid')
      : el.classList.contains('user-invalid-fallback');
    if (invalid) {
      if (announce && !announced.has(el)) {
        announceError(el);
        announced.add(el);
      }
      el.setAttribute('aria-invalid', 'true');
      linkError(el, true);
      flagged.add(el);
    } else if (flagged.has(el) || el.getAttribute('aria-invalid') !== 'true') {
      el.setAttribute('aria-invalid', 'false');
      linkError(el, false);
      flagged.delete(el);
      announced.delete(el);
      if (announcedField === el) {
        clearTimeout(announceTimer);
        announcer.textContent = '';
      }
    }
    syncSectionErrorFallback(el);
  };

  const updateFallbackState = (input, announce = false) => {
    if (!input.checkValidity) return;
    const isValid = input.validity.valid;
    input.classList.toggle('user-invalid-fallback', !isValid);
    input.classList.toggle('user-valid-fallback', isValid);
    syncAria(input, announce);
  };

  document.querySelectorAll(FIELD_SELECTOR).forEach((el) => syncAria(el));

  if (!supportsUserInvalid) {
    document.addEventListener(
      'blur',
      (e) => {
        const input = e.target;
        if (!input?.matches?.(FIELD_SELECTOR)) return;
        const state = dirtyState.get(input) || { hasInteracted: false, hasBlurred: false };
        state.hasBlurred = true;
        dirtyState.set(input, state);
        if (state.hasInteracted) updateFallbackState(input, true);
      },
      true
    );
    document.addEventListener('input', (e) => {
      const input = e.target;
      if (!input?.matches?.(FIELD_SELECTOR)) return;
      const state = dirtyState.get(input) || { hasInteracted: false, hasBlurred: false };
      state.hasInteracted = true;
      dirtyState.set(input, state);
      if (state.hasBlurred) updateFallbackState(input, false);
    });
    document.addEventListener(
      'change',
      (e) => {
        const input = e.target;
        if (!input?.matches?.(FIELD_SELECTOR)) return;
        dirtyState.set(input, { hasInteracted: true, hasBlurred: true });
        updateFallbackState(input, true);
      },
      true
    );
    document.addEventListener(
      'invalid',
      (e) => {
        const input = e.target;
        if (!input?.matches?.(FIELD_SELECTOR)) return;
        dirtyState.set(input, { hasInteracted: true, hasBlurred: true });
        announced.add(input);
        updateFallbackState(input, false);
      },
      true
    );
  } else {
    document.addEventListener('blur', (e) => syncAria(e.target, true), true);
    document.addEventListener('input', (e) => {
      if (e.target?.hasAttribute?.('aria-invalid')) syncAria(e.target);
    });
    document.addEventListener('change', (e) => syncAria(e.target, true), true);
    document.addEventListener(
      'invalid',
      (e) => {
        announced.add(e.target);
        syncAria(e.target);
      },
      true
    );
  }

  document.addEventListener(
    'reset',
    (e) => {
      const form = e.target;
      if (form.matches('.client-form')) {
        // Сервер қате кезінде қайтарған мәндер де тазаланады.
        form.elements.namedItem('full_name').defaultValue = '';
        form.elements.namedItem('contact').defaultValue = '';
      }
      setTimeout(() => {
        [...form.elements].forEach((el) => {
          dirtyState.delete(el);
          el.classList?.remove('user-invalid-fallback', 'user-valid-fallback');
          syncAria(el);
        });
        form.querySelectorAll('.has-error-fallback').forEach((sec) => sec.classList.remove('has-error-fallback'));
      });
    },
    true
  );

  // --- 3. <progress class="progress-ring"> attr() фоллбэгі ---
  if (!CSS.supports('width: attr(value type(<number>))')) {
    document.querySelectorAll('progress.progress-ring').forEach((progress) => {
      const applyValue = () => progress.style.setProperty('--value', progress.getAttribute('value') || '0');
      applyValue();
      const observer = new MutationObserver(applyValue);
      observer.observe(progress, { attributes: true, attributeFilter: ['value'] });
    });
  }

  // --- 4. Абонемент түрін (Лимитті / Лимитсіз) ауыстыру ---
  const visitsGroup = document.querySelector('[data-visits-group]');
  const remainingInput = document.querySelector('#remaining_visits');
  const syncVisitsVisibility = () => {
    if (!visitsGroup || !remainingInput) return;
    const unlimitedChecked = document.querySelector('input[name="kind"][value="unlimited"]:checked');
    const isUnlimited = Boolean(unlimitedChecked);
    visitsGroup.hidden = isUnlimited;
    remainingInput.required = !isUnlimited;
    remainingInput.disabled = isUnlimited;
    if (!isUnlimited && !remainingInput.value) {
      remainingInput.value = '12';
    }
  };
  if (visitsGroup && remainingInput) {
    syncVisitsVisibility();
    document.querySelectorAll('input[name="kind"]').forEach((radio) => {
      radio.addEventListener('change', syncVisitsVisibility);
    });
  }

  // --- 5. Күн, келу саны, сома және Request ID жылдам батырмалары ---
  const addDaysIso = (baseIso, days) => {
    const parts = (baseIso || '').split('-').map(Number);
    const base =
      parts.length === 3 && !parts.some(Number.isNaN)
        ? new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]))
        : new Date(Date.UTC(new Date().getFullYear(), new Date().getMonth(), new Date().getDate()));
    base.setUTCDate(base.getUTCDate() + days);
    return base.toISOString().slice(0, 10);
  };

  document.querySelectorAll('[data-set-days]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const days = Number(btn.dataset.setDays);
      const startInput = document.querySelector('#starts_on');
      const endInput = document.querySelector('#ends_on');
      if (!endInput || Number.isNaN(days)) return;
      if (startInput && !startInput.value) {
        startInput.value = addDaysIso('', 0);
      }
      const baseValue = startInput ? startInput.value : '';
      endInput.value = addDaysIso(baseValue, days);
      endInput.dispatchEvent(new Event('input', { bubbles: true }));
      endInput.dispatchEvent(new Event('change', { bubbles: true }));
    });
  });

  document.querySelectorAll('[data-set-visits]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const limitedRadio = document.querySelector('input[name="kind"][value="limited"]');
      if (limitedRadio) {
        limitedRadio.checked = true;
        syncVisitsVisibility();
      }
      if (!remainingInput) return;
      remainingInput.value = btn.dataset.setVisits || '12';
      remainingInput.dispatchEvent(new Event('input', { bubbles: true }));
      remainingInput.dispatchEvent(new Event('change', { bubbles: true }));
    });
  });

  const paySubmitBtn = document.querySelector('[data-pay-submit]');
  const updatePayButtonText = (amountVal) => {
    if (!paySubmitBtn) return;
    const clean = (amountVal || '').trim();
    if (clean && Number(clean) > 0) {
      paySubmitBtn.textContent = `${Number(clean).toLocaleString('kk-KZ')} ₸ төлемді тіркеу →`;
    } else {
      paySubmitBtn.textContent = 'Төлемді тіркеу →';
    }
  };

  const amountInput = document.querySelector('#amount');
  if (amountInput && paySubmitBtn) {
    updatePayButtonText(amountInput.value);
    amountInput.addEventListener('input', () => updatePayButtonText(amountInput.value));
  }

  document.querySelectorAll('[data-set-amount]').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (!amountInput) return;
      amountInput.value = btn.dataset.setAmount || '';
      amountInput.dispatchEvent(new Event('input', { bubbles: true }));
      amountInput.dispatchEvent(new Event('change', { bubbles: true }));
    });
  });

  document.querySelectorAll('[data-gen-id]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const prefix = btn.dataset.genId || 'req';
      const target = document.querySelector(btn.dataset.target || '');
      if (!target) return;
      const rand =
        window.crypto?.getRandomValues
          ? Array.from(window.crypto.getRandomValues(new Uint8Array(3)))
              .map((b) => b.toString(16).padStart(2, '0'))
              .join('')
          : Math.random().toString(16).slice(2, 8);
      target.value = `${prefix}-${rand}`;
      target.dispatchEvent(new Event('input', { bubbles: true }));
      target.dispatchEvent(new Event('change', { bubbles: true }));
    });
  });

  // --- 6. Құпиясөзді көрсету/жасыру батырмасы ---
  document.querySelectorAll('[data-toggle-pw]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const scope = btn.dataset.togglePw;
      const form = btn.closest('form') || document;
      const inputs =
        scope === 'all'
          ? [...form.querySelectorAll('input[name="password"], input[name="confirmation"]')]
          : [document.getElementById(scope)].filter(Boolean);
      if (!inputs.length) return;
      const show = btn.getAttribute('aria-pressed') !== 'true';
      inputs.forEach((inp) => {
        inp.type = show ? 'text' : 'password';
      });
      btn.setAttribute('aria-pressed', show ? 'true' : 'false');
      const russian = localStorage.getItem('fitclub-language') === 'ru';
      btn.textContent = show ? (russian ? 'Скрыть' : 'Жасыру') : (russian ? 'Показать' : 'Көрсету');
    });
  });

  // --- 7. Қос жіберуден (double-post) қорғау ---
  document.querySelectorAll('form[method="post"]').forEach((form) => {
    form.addEventListener('submit', (e) => {
      if (form.dataset.submitting === 'true') {
        e.preventDefault();
        return;
      }
      if (form.checkValidity()) {
        form.dataset.submitting = 'true';
        const submitBtns = form.querySelectorAll('button[type="submit"], input[type="submit"]');
        setTimeout(() => {
          submitBtns.forEach((btn) => {
            btn.disabled = true;
          });
        }, 0);
      }
    });
  });
})();
// Негізгі интерфейс мәтіндері; енгізілген мәндер өзгермейді.
const ru = {
  'Тазалау': 'Очистить',
  'Басты бет':'Главная','Клуб туралы':'О клубе','Мүмкіндіктер':'Возможности','Кесте':'Расписание','Кіру':'Вход','Тіркелу':'Регистрация','Толығырақ':'Подробнее','Кабинет ашу →':'Открыть кабинет →',
  'Басқару панелі':'Панель управления','Клиенттер':'Клиенты','Жаттығулар':'Тренировки','Менің кабинетім':'Личный кабинет','Клуб көмегі':'Помощь клуба','Көмек':'Помощь','Жүйеден шығу':'Выйти','Шығу':'Выйти','Әкімші':'Администратор','Клуб мүшесі':'Клиент клуба',
  'Жаттығулар кестесі':'Расписание тренировок','Жаттығу қосу':'Добавить занятие','Кестеге қосу':'Добавить в расписание','Жаттықтырушы':'Тренер','Бос орын:':'Свободных мест:','Орын жоқ':'Мест нет','Жазылу':'Записаться','Жазылудан бас тарту':'Отменить запись','Жазылу үшін кіру':'Войти для записи',
  'Клуб көрсеткіштері':'Показатели клуба','Белсенді клиенттер':'Активные клиенты','Топтық қатысу':'Групповые посещения','Еркін келу':'Свободные посещения','Барлық қатысу':'Все посещения','Төлем жиыны':'Сумма платежей','Күндік түсім':'Выручка по дням','Дерек жоқ':'Нет данных','Көрсету':'Показать','Басталуы':'Начало','Аяқталуы':'Конец',
  'Қызметкерлер кеңістігі':'Кабинет сотрудников','Қызметкер қосу':'Добавить сотрудника','Байланыс':'Контакт','Құпиясөз':'Пароль','Менеджер':'Менеджер','Сақтау':'Сохранить','Броньсыз келу':'Посещение без записи','Залға келді':'Пришёл в зал','Сабақтар':'Занятия','Қатысты':'Посетил','Қатысуды белгілеу':'Отметить посещение','Сабаққа жазу':'Записать на занятие',
  'Өзгерістер журналы':'Журнал изменений','Жазба нөмірі':'Номер записи','Іздеу':'Поиск','Уақыт':'Время','Автор':'Автор','Нысан':'Объект','Әрекет':'Действие',
  'Тариф таңдау және ұзарту':'Выбор и продление тарифа','Таңдау / ұзарту':'Выбрать / продлить','Демо төлем':'Демо оплата','Демо төлемді растау':'Подтвердить демо оплату','Кабинетке оралу':'Вернуться в кабинет',
  'Сұрақ':'Вопрос','Жауап іздеу':'Найти ответ','Анықтамадан табылды':'Найдено в справке','Нақтылау қажет':'Нужно уточнить','Клиент табылмады':'Клиент не найден','Тарих бос':'История пуста','Төлем күйі':'Статус платежа','Абонемент түрі':'Тип абонемента',
  'Кіру деректері қате.':'Неверные данные для входа.','Қатысу тіркелді.':'Посещение зарегистрировано.','Жаттығу кестеге қосылды.':'Занятие добавлено в расписание.','Жаттығуға жазылдыңыз.':'Вы записались на тренировку.','Жазылу тоқтатылды.':'Запись отменена.'
};
Object.assign(ru, {
  'Бағыттар':'Направления','Жаттықтырушылар':'Тренеры','Тарифтер':'Тарифы','Сынақ жаттығуы':'Пробная тренировка',
  'FITCLUB · ЖАТТЫҒУ КЕҢІСТІГІ':'FITCLUB · ПРОСТРАНСТВО ДВИЖЕНИЯ','Жаттығу жолыңыз':'Ваш путь к тренировкам','осында басталады.':'начинается здесь.',
  'Өзіңізге сай бағытты таңдаңыз. Кестені және тарифтерді тіркелмей-ақ көріңіз — жеке кабинет кейін қажет болады.':'Выберите своё направление. Смотрите расписание и тарифы без регистрации — личный кабинет понадобится позже.',
  'Сынақ жаттығуына өтінім →':'Заявка на пробную тренировку →','Кестені көру':'Смотреть расписание','Көрнекі суреттер мен тарифтер — демонстрациялық үлгі.':'Изображения и тарифы приведены для демонстрации.',
  'ТӨМЕН ҚАРАҢЫЗ':'ЛИСТАЙТЕ НИЖЕ','Қай бағыт сізге жақын?':'Какое направление вам ближе?','Күш жаттығулары':'Силовые тренировки','Йога':'Йога','Бокс':'Бокс','Функционалдық жаттығу':'Функциональная тренировка',
  'Жаттығу — бірге оңайырақ':'Тренироваться вместе легче','Төмендегі фотолар — дизайнға арналған үлгі. Нақты жаттықтырушының аты кестеде көрсетіледі.':'Фото ниже используются для демонстрации дизайна. Имя тренера указано в расписании.',
  'Кестеден өз уақытыңызды табыңыз':'Найдите удобное время в расписании','Толық кесте ↗':'Полное расписание ↗','Сабақты көру →':'Смотреть занятие →',
  'Өзіңізге сай тариф':'Тариф под ваш ритм','Бұл — демонстрациялық бағалар. Таңдау мен төлемді растау тек сынақ режимінде іске асады.':'Это демонстрационные цены. Выбор и подтверждение оплаты работают только в тестовом режиме.',
  'Негізгі · 8 келу':'Базовый · 8 посещений','Лимитсіз · 30 күн':'Безлимитный · 30 дней','Айына 8 келу':'8 посещений в месяц','Күн сайын өз ырғағыңызбен':'Занимайтесь в своём ритме каждый день','Тарифті таңдау →':'Выбрать тариф →',
  'Алдымен көріп шығыңыз':'Сначала попробуйте','Аты-жөніңіз':'Ваше имя','Телефон немесе email':'Телефон или email','Қызықтыратын бағыт':'Интересующее направление','Өтінім қалдыру →':'Оставить заявку →',
  'Өтінімді қарау үшін көрсетілген байланысымды өңдеуге келісемін.':'Согласен на обработку указанного контакта для рассмотрения заявки.',
  'Өзіңізге ыңғайлы сабақты таңдаңыз':'Выберите удобное занятие','Уақытты, жаттықтырушыны және бос орындарды бір жерден көріңіз.':'Смотрите время, тренера и свободные места в одном месте.','Бір сабақтан бастаңыз.':'Начните с одного занятия.','Жазылу →':'Записаться →','Тіркелу':'Регистрация',
  'Жаттығулар, абонемент және келулеріңіз — бір жерде.':'Тренировки, абонемент и посещения — в одном месте.','Жаттығулар кестесі →':'Расписание тренировок →','МЕНІҢ КЕЛУЛЕРІМ':'МОИ ПОСЕЩЕНИЯ','АЛДАҒЫ САБАҚТАР':'ПРЕДСТОЯЩИЕ ЗАНЯТИЯ','АБОНЕМЕНТ':'АБОНЕМЕНТ',
  'Тіркелген зал және топтық келулер':'Зарегистрированные посещения зала и групповых занятий','Белсенді жазылулар':'Активные записи','Қалған күн':'Дней осталось','Лимитсіз абонемент':'Безлимитный абонемент','Лимитті абонемент':'Абонемент с лимитом',
  'Абонементті уақытша тоқтату':'Заморозить абонемент','7 күнге мұздату':'Заморозить на 7 дней','Жақын күндердегі сабақтар':'Ближайшие занятия','Соңғы келулерім':'Последние посещения','Абонемент тарихы':'История абонемента','Алдымен тариф таңдаңыз →':'Сначала выберите тариф →',
  'Тариф таңдау және ұзарту':'Выбрать или продлить абонемент','Таңдау →':'Выбрать →','Тариф дайын':'Тариф готов','Демо төлемді растау →':'Подтвердить демо оплату →','Сабақ таңдауға өту →':'Выбрать занятие →','Кабинетке қайту':'Вернуться в кабинет',
  'МЕНІҢ FITCLUB КЕҢІСТІГІМ':'МОЁ ПРОСТРАНСТВО FITCLUB','Жеке кабинет':'Личный кабинет','КЛУБ МҮШЕСІНІҢ ПРОФИЛІ':'ПРОФИЛЬ КЛИЕНТА КЛУБА','КЛУБ МҮШЕСІНІҢ ЦИФРЛЫҚ КАРТАСЫ':'ЦИФРОВАЯ КАРТА КЛУБА',
  'ҮЗІЛІС ҚАЖЕТ ПЕ?':'НУЖЕН ПЕРЕРЫВ?','СІЗГЕ ЫҢҒАЙЛЫ УАҚЫТ':'УДОБНОЕ ДЛЯ ВАС ВРЕМЯ','ЖЕКЕ ЫРҒАҚ':'ЛИЧНЫЙ РИТМ','ТАРИХ ЖӘНЕ ТӨЛЕМДЕР':'ИСТОРИЯ И ПЛАТЕЖИ','КЕЛЕСІ ҚАДАМ':'СЛЕДУЮЩИЙ ШАГ',
  'Көрнекі сурет':'Иллюстрация','Бағыттың көрнекі суреті · нақты жаттықтырушы емес':'Иллюстрация направления · не фото тренера','Белсенді':'Активен','Аяқталған':'Завершён','Мұздатылған':'Заморожен','Кейін басталады':'Начнётся позже',
  '30 күн':'30 дней','/ 30 күн':'/ 30 дней','Сіз жазылдыңыз':'Вы записаны','Төленді':'Оплачено','Күтілуде':'Ожидается','Болдырылмады':'Отменено',
  'СЫНАҚ РЕЖИМІ':'ТЕСТОВЫЙ РЕЖИМ','АЛҒАШҚЫ ҚАДАМ':'ПЕРВЫЙ ШАГ','АШЫҚ БАҒА':'ОТКРЫТЫЕ ЦЕНЫ','АДАМДАР':'ЛЮДИ','АЛДАҒЫ КҮНДЕР':'БЛИЖАЙШИЕ ДНИ'
});
Object.assign(ru, {
  'Бастау оңай.':'Начать просто.','БІР ҚАДАМ':'ОДИН ШАГ','Кабинет ашу':'Создать кабинет',
  'Кабинетіңізді ашыңыз. Тариф пен жаттығуды өзіңізге ыңғайлы уақытта таңдайсыз.':'Создайте кабинет. Тариф и тренировку выберете в удобное время.',
  'Кестені тіркелмей де көруге болады.':'Расписание доступно без регистрации.',
  'Үш өрісті толтырыңыз. Содан кейін бірден кабинетке кіресіз.':'Заполните три поля и сразу войдите в кабинет.',
  'ТАҢДАЛҒАН ТАРИФ':'ВЫБРАННЫЙ ТАРИФ','Таңдалған тариф':'Выбранный тариф',
  'Келесі бетте демо төлемді растайсыз. Нақты ақша алынбайды.':'На следующей странице подтвердите демо оплату. Деньги не списываются.',
  'Осы дерекпен кейін кіресіз.':'По этим данным вы будете входить.','Кемінде 8 таңба':'Не менее 8 символов',
  'Кабинет ашып, тарифке өту →':'Создать кабинет и перейти к тарифу →','Аккаунтыңыз бар ма?':'Уже есть аккаунт?',
  'Аты-жөніңіз':'Ваше имя','Менің профилім':'Мой профиль',
  'Кабинетте көрсетілетін атыңызды өзгерте аласыз.':'Вы можете изменить имя, которое видно в кабинете.',
  'Кіру дерегі:':'Данные для входа:','Баптаулар':'Настройки','Абонемент':'Абонемент',
  'Жазылуларым':'Мои записи','Сабақ таңдау →':'Выбрать занятие →','Сабақтарды көру':'Посмотреть занятия',
  'Алдағы жазылуларым':'Предстоящие записи','МЕНІҢ ЖОСПАРЫМ':'МОЙ ПЛАН',
  'Кестеден сабақ таңдау ↗':'Выбрать занятие в расписании ↗',
  'Әзірге сабаққа жазылмадыңыз.':'Вы пока не записаны на занятия.','Бос сабақтарды көру →':'Посмотреть свободные занятия →',
  'Сіз жазылдыңыз · көру':'Вы записаны · посмотреть','Тариф таңдау →':'Выбрать тариф →',
  'Барлық бағыт':'Все направления','Күш':'Силовые','Функционалдық':'Функциональные',
  'Бос орындар ғана':'Только свободные места','сабақ көрсетілді':'занятий показано','Сәйкес сабақ табылмады':'Подходящих занятий нет',
  'Басқа бағытты таңдаңыз немесе бос орын сүзгісін өшіріңіз.':'Выберите другое направление или отключите фильтр свободных мест.'
});
Object.assign(ru, {
  'ЖАТТЫҒУ КЕҢІСТІГІ':'ПРОСТРАНСТВО ТРЕНИРОВОК','Жаттығу кеңістігі':'Пространство тренировок','← Басты бет':'← Главная',
  '+7 700 000 00 00 немесе email':'+7 700 000 00 00 или email',
  'Ескерту: таңбалар экранда ашық көрінеді.':'Внимание: символы будут видны на экране.',
  'ҚОШ КЕЛДІҢІЗ':'ДОБРО ПОЖАЛОВАТЬ','FITCLUB · ҚОШ КЕЛДІҢІЗ':'FITCLUB · ДОБРО ПОЖАЛОВАТЬ',
  'Клубқа қайта':'Вернитесь в клуб','оралыңыз.':'снова.','Жүйеге кіру':'Вход в кабинет',
  'Жаттығулар, абонемент және келулеріңіз осы жерде. Клуб командасына да өз жұмыс кеңістігі ашылады.':'Тренировки, абонемент и посещения — здесь. У команды клуба своё рабочее место.',
  'Жаттығуға жол бір жерден басталады.':'Ваш путь к тренировкам начинается здесь.',
  'Жұмыс кеңістігіне немесе жеке кабинетке кіру үшін деректеріңізді енгізіңіз.':'Введите свои данные, чтобы войти в кабинет.',
  'Логин немесе байланыс':'Логин или контакт','Әкімші логині немесе тіркелген email / телефон.':'Логин администратора или ваш email / телефон.',
  'Кіру →':'Войти →','Клиентсіз бе?':'Ещё нет аккаунта?','Демо ортасы':'Демо среда',
  'Кабинет баптаулары':'Настройки кабинета','Көріністі және өзіңізге қызық жаттығуларды таңдаңыз.':'Выберите внешний вид и интересные вам тренировки.',
  '← Кабинетке қайту':'← Вернуться в кабинет','Түс тақырыбы':'Цветовая тема',
  'Таңдаған түсіңіз жеке кабинетте және жаттығулар бетінде сақталады.':'Выбранная тема сохранится в кабинете и расписании.',
  'Орман':'Лес','Құм':'Песок','Көк':'Океан',
  'Қалаған жаттығу бағыты':'Любимое направление',
  'Таңдалған бағыттағы сабақтар кабинеттегі ұсыныстарда алдымен көрсетіледі.':'Занятия выбранного направления будут первыми в рекомендациях.',
  'Қозғалыс әсерлері':'Анимации','Бөлімдер ашылғанда және сандар жаңарғанда көрсетілетін әсерлер.':'Анимация открытия разделов и обновления показателей.',
  'Қосу':'Включить','Өшіру':'Выключить','Баптауларды сақтау':'Сохранить настройки',
  'Жүйедегі қозғалысты азайту таңдауы да ескеріледі.':'Системная настройка уменьшения движения также учитывается.',
  'Қалаған бағыт:':'Любимое направление:','Өзгерту':'Изменить'
});
Object.assign(ru, {
  'Өз күшіңді':'Раскрой силу', 'аш.':'в себе.',
  'Күш, тепе-теңдік және қарқын. Бағытыңды таңда, кестеден бос орынды көріп, өз уақытыңды белгіле.':'Сила, баланс и ритм. Выбери направление, посмотри свободные места и запланируй тренировку.',
  'Жаттығуды таңда':'Выбрать тренировку',
  'Суреттер мен бағалар — демонстрациялық үлгі.':'Фотографии и цены показаны как демонстрация.',
  'Көмекші':'Помощник', 'Көмекшіге сұрақ қою →':'Спросить помощника →',
  'Жаттықтырушының аты жарияланған кестеден алынады. Фотолар — бағыттың көрнекі суреті, нақты адамның портреті емес.':'Имена тренеров взяты из опубликованного расписания. Фотографии показывают направления и не являются портретами этих людей.',
  'Кесте, жазылу, абонемент пен төлем туралы сұраңыз. Көмекші клуб анықтамасын және жарияланған сабақтарды іздейді.':'Спросите о расписании, записи, абонементе или оплате. Помощник ищет ответ в справке клуба и опубликованных занятиях.',
  'Дайын сұрақтар':'Готовые вопросы', 'Алдағы сабақтар':'Ближайшие занятия',
  'Абонемент мерзімі':'Срок абонемента', 'Тариф таңдауға көмек':'Помочь выбрать тариф',
  'Кестені ашу →':'Открыть расписание →', 'Тарифтерді қарау →':'Посмотреть тарифы →',
  'ЖЕРГІЛІКТІ AI КӨМЕКШІСІ':'ЛОКАЛЬНЫЙ AI ПОМОЩНИК',
  'Сұрағыңызға жауап табыңыз':'Найдите ответ на свой вопрос',
  'Мысалы: абонемент мерзімін қайдан көремін?':'Например: где посмотреть срок абонемента?',
  'Аты-жөніңізді, телефонды, ЖСН-ді немесе төлем дерегін жазбаңыз. Сұрақ сыртқы AI қызметіне жіберілмейді және сақталмайды.':'Не указывайте имя, телефон, ИИН или платёжные данные. Вопрос не отправляется во внешний AI сервис и не сохраняется.',
  'Мәзір':'Меню', 'Интерфейс тілі':'Язык интерфейса',
  'Кабинетім':'Кабинет', 'FITCLUB · ТІРІ КЕСТЕ':'FITCLUB · ЖИВОЕ РАСПИСАНИЕ',
  'ҚОЗҒАЛЫСҚА УАҚЫТ ТАБЫҢЫЗ':'НАЙДИТЕ ВРЕМЯ ДЛЯ ДВИЖЕНИЯ',
  'Жазылу үшін белсенді абонемент қажет. Сурет — демонстрациялық.':'Для записи нужен действующий абонемент. Изображение демонстрационное.',
  '01 / ҚУАТ':'01 / СИЛА', '02 / ТЕПЕ-ТЕҢДІК':'02 / БАЛАНС',
  '03 / ҚОЗҒАЛЫС':'03 / ДВИЖЕНИЕ', '04 / ҚАРҚЫН':'04 / ТЕМП',
  'Жеке мақсатқа сай қарқын мен жүйелі жаттығу.':'Системные тренировки в удобном для вас темпе.',
  'Қозғалыс, икемділік және тынысқа көңіл бөлу.':'Движение, гибкость и внимание к дыханию.',
  'Жаттықтырушымен бірге техникаға назар аудару.':'Техника и работа с тренером.',
  'Әртүрлі қозғалысты біріктіретін сабақтар.':'Занятия с разными видами движения.',
  'Кестені көру ↗':'Смотреть расписание ↗',
  'Тіркелмей сынақ жаттығуына өтінім қалдырыңыз. Бұл демо ортада өтінімді тек жүйе әкімшісі көреді; клубтан нақты қоңырау жасалмайды.':'Оставьте заявку на пробную тренировку без регистрации. В этой демо среде заявку увидит только администратор; звонка от клуба не будет.',
  'Демонстрациялық клуб концепциясы · нақты клуб деректері пайдаланылмайды':'Демонстрационная концепция клуба · реальные данные клуба не используются',
  'Кесте әзірге бос. Жаңа сабақ жарияланғанда осы жерде көрсетіледі.':'Расписание пока пустое. Новые занятия появятся здесь после публикации.',
  'Жаттықтырушылар жарияланған сабақтармен бірге көрсетіледі.':'Тренеры появятся вместе с опубликованными занятиями.',
  'Бағыт бойынша сүзгі':'Фильтр по направлению', 'Қонақ мәзірі':'Меню гостя',
  'FITCLUB / ЖАТТЫҒУ КЕҢІСТІГІ':'FITCLUB / ПРОСТРАНСТВО ТРЕНИРОВОК',
  'БАСТАУ':'НАЧАЛО', 'ЕРКІН ҚАРҚЫН':'СВОБОДНЫЙ РИТМ',
  'Күш жаттығуы':'Силовая тренировка',
  'Жаттығу бағытының көрнекі суреті':'Иллюстрация направления тренировки',
  'Жаңа клиент':'Новый клиент', 'Белсенді абонементтер':'Активные абонементы',
  'Осы айдағы төлем':'Платежи за месяц', 'Күтудегі төлемдер':'Ожидающие платежи',
  'Назар аударатын абонементтер':'Абонементы, требующие внимания',
  'Клиенттер →':'Клиенты →', 'Соңғы клиенттер':'Последние клиенты',
  'Барлығы →':'Все →', 'Лимит аз':'Мало посещений', 'Ұзарту →':'Продлить →',
  'Жарамдылық кезеңі:':'Период действия:', 'Қалған күн:':'Осталось дней:',
  'Қолжетімділік:':'Доступ:', 'Шектеусіз кіру':'Без ограничений',
  'Демо ережесі: бір рет 7 күнге мұздатуға болады. Аяқталу мерзімі 7 күнге ұзарады. Алдағы 7 күнге жазылған сабақты алдымен тоқтатыңыз.':'Демо правило: абонемент можно заморозить один раз на 7 дней. Срок продлится на 7 дней. Сначала отмените записи на ближайшую неделю.',
  'Алғашқы келуіңіз тіркелгенде тарих осы жерде пайда болады.':'История появится здесь после первого посещения.',
  'Демо төлем: нақты банк операциясы жасалмайды.':'Демо оплата: реальной банковской операции нет.',
  'Түнгі лайм':'Ночной лайм', 'Қола':'Бронза', 'Мұз':'Лёд'
});
Object.assign(ru, {
  "Кабинетіңізді ашып, таңдаған тарифіңізге өтіңіз.": "Создайте кабинет и перейдите к выбранному тарифу.",
  "Кабинетіңізді ашыңыз. Тарифті кейін де таңдауға болады.": "Создайте кабинет. Тариф можно выбрать позже.",
  "Жазылу үшін белсенді абонемент қажет.": "Для записи нужен действующий абонемент.",
  "Бос орын": "Свободные места",
  "Жарамды абонемент қажет": "Нужен действующий абонемент",
  "Клиент нөмірі · кіру коды емес": "Номер клиента · не код входа",
  "Лимитсіз": "Безлимитный",
  "Төлем:": "Оплата:",
  "ШЕКТЕУСІЗ": "БЕЗЛИМИТНЫЙ",
  "1 · Тариф таңдалды": "1 · Тариф выбран",
  "2 · Демо растау": "2 · Демо подтверждение",
  "3 · Сабаққа жазылу": "3 · Запись на занятие",
  "Төмендегі растау тек демо абонемент ашады. Kaspi немесе Halyk арқылы нақты ақша аударылмайды, карта деректері сұралмайды.": "Подтверждение открывает демонстрационный абонемент. Деньги через Kaspi или Halyk не переводятся, данные карты не запрашиваются.",
  "Таңдалған нұсқа:": "Выбранный способ:",
  "Басталу күні": "Дата начала",
  "Аяқталу күні": "Дата окончания",
  "Тарифті растау": "Подтверждение тарифа",
  "Жаттығулар кестесі": "Расписание тренировок",
  "GROQ AI КӨМЕКШІСІ": "GROQ AI ПОМОЩНИК",
  "Жеке деректерді жазбаңыз: телефон, email және ЖСН автоматты түрде сүзіледі, сұрақ дерекқорда сақталмайды.": "Не указывайте личные данные. Телефон, email и ИИН фильтруются автоматически. Вопрос не сохраняется в базе.",
  "ҚОЗҒАЛЫС": "ДВИЖЕНИЕ",
  "КҮШ": "СИЛА",
  "ТЕПЕ-ТЕҢДІК": "БАЛАНС",
  "ӨЗ ЫРҒАҒЫҢ": "ТВОЙ РИТМ",
  "Кіру деректері қате.": "Неверные данные для входа.",
  "Жаттығуға жазылдыңыз.": "Вы записаны на тренировку.",
  "Жазылу тоқтатылды.": "Запись отменена.",
  "Демо төлем расталды. Енді кестеден сабақ таңдаңыз.": "Демо оплата подтверждена. Выберите занятие в расписании.",
  "Менің жазылуларым": "Мои записи",
  "Баптаулар сақталды.": "Настройки сохранены.",
  "Абонемент кезеңінен қалған уақыт": "Оставшееся время действия абонемента",
  "Жарамдылық кезеңі:": "Период действия:"
});
const reverseTranslations = Object.fromEntries(Object.entries(ru).map(([key, value]) => [value, key]));
const languageSources = new WeakMap();
const translatedNodes = new WeakMap();
const languageAttributes = new WeakMap();
function applyLanguage(lang) {
  document.documentElement.lang = lang;
  document.querySelectorAll('[data-language]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.language === lang));
  });
  document.querySelectorAll('body *:not(script):not(style)').forEach(element => {
    for (const node of element.childNodes) {
      if (node.nodeType !== Node.TEXT_NODE) continue;
      if (!languageSources.has(node) || node.textContent !== translatedNodes.get(node)) {
        const value = node.textContent.trim();
        languageSources.set(node, node.textContent.replace(value, reverseTranslations[value] || value));
      }
      const source = languageSources.get(node);
      const value = source.trim();
      let translated = source;
      if (lang === 'ru') {
        if (ru[value]) translated = source.replace(value, ru[value]);
        translated = translated
          .replace(/Жаттықтырушы:/g, 'Тренер:')
          .replace(/(\d+) бос орын/g, '$1 свободных мест')
          .replace(/(\d+) минут/g, '$1 минут')
          .replace(/(\d+) келу қалды/g, 'Осталось посещений: $1')
          .replace(/(\d+) келу/g, '$1 посещений');
      }
      if (node.textContent !== translated) node.textContent = translated;
      translatedNodes.set(node, translated);
    }
    let originals = languageAttributes.get(element);
    if (!originals) {
      originals = {};
      for (const attribute of ['placeholder', 'title', 'aria-label']) {
        originals[attribute] = element.getAttribute(attribute);
      }
      languageAttributes.set(element, originals);
    }
    for (const [attribute, original] of Object.entries(originals)) {
      if (original) element.setAttribute(attribute, lang === 'ru' ? (ru[original] || original) : original);
    }
  });
}
document.querySelectorAll('[data-language]').forEach(button=>button.addEventListener('click',()=>{localStorage.setItem('fitclub-language',button.dataset.language);applyLanguage(button.dataset.language)}));
applyLanguage(localStorage.getItem('fitclub-language')==='ru'?'ru':'kk');
const assistantForm = document.querySelector('.assistant-form');
if (assistantForm) {
  const questionInput = assistantForm.querySelector('[name="question"]');
  const languageInput = assistantForm.querySelector('[name="language"]');
  const syncAssistantLanguage = () => {
    languageInput.value = localStorage.getItem('fitclub-language') === 'ru' ? 'ru' : 'kk';
  };
  syncAssistantLanguage();
  assistantForm.addEventListener('submit', syncAssistantLanguage);
  document.querySelectorAll('[data-assistant-question]').forEach((button) => {
    button.addEventListener('click', () => {
      questionInput.value = languageInput.value === 'ru' ? button.dataset.assistantQuestionRu : button.dataset.assistantQuestion;
      syncAssistantLanguage();
      assistantForm.requestSubmit();
    });
  });
  document.querySelectorAll('[data-language]').forEach((button) => {
    button.addEventListener('click', () => {
      syncAssistantLanguage();
      if (questionInput.value && document.querySelector('.assistant-answer')) {
        assistantForm.requestSubmit();
      }
    });
  });
}
