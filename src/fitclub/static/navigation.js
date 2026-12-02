// Шағын экрандағы мәзір пернетақтамен де ашылады.
const siteMenu = document.querySelector('.sidebar-menu-toggle');
if (siteMenu) {
  const sidebar = siteMenu.closest('.sidebar');
  const closeMenu = () => {
    sidebar.dataset.menuOpen = 'false';
    siteMenu.setAttribute('aria-expanded', 'false');
  };
  siteMenu.addEventListener('click', () => {
    const isOpen = sidebar.dataset.menuOpen === 'true';
    sidebar.dataset.menuOpen = String(!isOpen);
    siteMenu.setAttribute('aria-expanded', String(!isOpen));
  });
  sidebar.querySelectorAll('nav a').forEach((link) => link.addEventListener('click', closeMenu));
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeMenu();
  });
}
