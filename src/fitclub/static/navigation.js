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


// A portal anchor is one destination within the client navigation.
const clientNavigation = document.querySelector('body.client-page #site-navigation');
if (clientNavigation) {
  const updateClientNavigation = () => {
    const currentHash = location.pathname === '/portal' && ['#bookings', '#tariffs'].includes(location.hash)
      ? location.hash : '';
    clientNavigation.querySelectorAll('a').forEach((link) => {
      const target = new URL(link.href);
      const active = target.pathname === location.pathname && target.hash === currentHash;
      link.classList.toggle('active', active);
      if (active) link.setAttribute('aria-current', target.hash ? 'location' : 'page');
      else link.removeAttribute('aria-current');
    });
  };
  updateClientNavigation();
  window.addEventListener('hashchange', updateClientNavigation);
}
