// Клиент таңдаған тақырып пен қозғалыс әсерін сақталған баптаумен сәйкестендіру.
const publicNavigation = document.querySelector('.club-nav');
const languageSwitch = document.querySelector('.language-switch');
if (publicNavigation && languageSwitch) {
  publicNavigation.insertBefore(languageSwitch, publicNavigation.querySelector('.club-nav-actions'));
}

const settingsForm = document.querySelector('[data-preferences-form]');
if (settingsForm) {
  settingsForm.querySelectorAll('input[name="theme"]').forEach((input) => {
    input.addEventListener('change', () => {
      document.body.classList.remove('theme-forest', 'theme-sand', 'theme-ocean');
      document.body.classList.add(`theme-${input.value}`);
    });
  });
  settingsForm.querySelectorAll('input[name="motion"]').forEach((input) => {
    input.addEventListener('change', () => document.body.classList.toggle('motion-off', input.value === 'off'));
  });
}

const motionAllowed = !document.body.classList.contains('motion-off')
  && !window.matchMedia('(prefers-reduced-motion: reduce)').matches;

if (motionAllowed && 'IntersectionObserver' in window) {
  const sections = document.querySelectorAll('.club-site .club-section, .club-site .club-trial, body.client-page .digital-pass, body.client-page .club-portal-section, body.client-page .club-schedule-day');
  sections.forEach((section) => section.classList.add('reveal'));
  document.documentElement.classList.add('motion-ready');
  const observer = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (entry.isIntersecting) {
        entry.target.classList.add('in-view');
        observer.unobserve(entry.target);
      }
    });
  }, { threshold: 0.08, rootMargin: '0px 0px 40px 0px' });
  sections.forEach((section) => observer.observe(section));
}

if (motionAllowed) {
  document.querySelectorAll('[data-count]').forEach((element) => {
    const target = Number(element.dataset.count);
    if (!Number.isInteger(target) || target <= 0 || target > 10000) return;
    element.setAttribute('aria-label', String(target));
    element.textContent = '0';
    let started;
    const step = (time) => {
      if (started === undefined) started = time;
      const progress = Math.min((time - started) / 850, 1);
      element.textContent = String(Math.round(target * (1 - (1 - progress) ** 3)));
      if (progress < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
}
