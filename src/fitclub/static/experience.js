// Көрінетін бөлімдер ғана жұмсақ ашылады; қозғалысты өшіргендерге әсер берілмейді.
if ('IntersectionObserver' in window && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
  const sections = document.querySelectorAll('.club-section, .club-trial, .club-portal-highlights, .digital-pass, .club-schedule-day, .executive-hero, .workspace-panel');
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
