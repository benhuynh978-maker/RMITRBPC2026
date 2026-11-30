// Primary navigation. `hash` items are sections of the home page (/#id); `path` items are routes; `href` items are separate pages
// served as static files next to the app (full page load, not the router), e.g. the embedded dashboard under /dashboard/.
// Labels come from the `nav.<key>` dictionary keys.
export const NAV_ITEMS = [
  { key: 'problem', hash: 'van-de' },
  { key: 'solution', hash: 'giai-phap' },
  { key: 'how', hash: 'cach-hoat-dong' },
  { key: 'tryAi', path: '/thu-ai' },
  { key: 'lab', path: '/hieu-chinh' },
  { key: 'city', path: '/ban-do' },
  { key: 'dashboard', href: '/dashboard/' },
  { key: 'contact', hash: 'lien-he' },
];

/** Router `to` value for a nav item: home-page sections become `/#id` so they work from any route. */
export const navTarget = (item) => (item.hash ? { pathname: '/', hash: `#${item.hash}` } : item.path);
