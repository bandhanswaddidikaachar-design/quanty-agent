/* Quantrinity account switcher overlay — static, no build step.
 * Fetches /api/auth/me (same-origin cookies); renders nothing when signed out.
 * Hidden on /login and /auth/* pages. */
(function () {
  'use strict';

  if (window.__quantosAccountSwitcher) return;
  window.__quantosAccountSwitcher = true;

  var p = window.location.pathname || '/';
  function isAuthPath(pathname) {
    return (
      pathname === '/login' ||
      pathname.indexOf('/login/') === 0 ||
      pathname === '/auth' ||
      pathname.indexOf('/auth/') === 0
    );
  }
  if (isAuthPath(p)) return;

  var APPS = [
    { id: 'mail', name: 'QuantMail', tagline: 'Mail & Calendar', url: 'https://quantmail.in', mark: 'M' },
    { id: 'git', name: 'QuantGit', tagline: 'Repositories & QuantCode', url: 'https://git.quantrinity.in', mark: 'G' },
    { id: 'zing', name: 'QuantZing', tagline: 'Social & Short Video Feed', url: 'https://quantzing.quantrinity.in', mark: 'Z' },
    { id: 'cooks', name: 'QuantCooks', tagline: 'AI Video & Creative Studio', url: 'https://cooks.quantrinity.in', mark: 'C' },
    { id: 'quanty', name: 'Quanty', tagline: 'Your AI workspace', url: 'https://quanty.quantrinity.in', mark: 'Q', current: true },
    { id: 'admin', name: 'Admin', tagline: 'Quantrinity control', url: 'https://admin.quantrinity.in', mark: 'A' }
  ];

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text != null) node.textContent = text;
    return node;
  }

  function initialOf(name) {
    var s = String(name || '').trim();
    if (!s) return 'Q';
    var ch = s.charAt(0);
    return ch.toUpperCase();
  }

  function render(me) {
    if (isAuthPath(window.location.pathname || '/')) return;
    if (document.querySelector('[data-quantos-account]')) return;

    var display = String(me.display_name || '').trim();
    var email = String(me.email || '').trim();
    var userId = String(me.user_id || '').trim();
    var label = display || email || userId || 'Account';
    var sub = display && email ? email : email && email !== label ? email : userId && userId !== label ? userId : 'Signed in';

    var root = el('div', 'qa-root');
    root.setAttribute('data-quantos-account', '');
    root.setAttribute('data-provider', String(me.provider || ''));

    var panel = el('div', 'qa-panel');
    panel.id = 'quantos-account-panel';
    panel.setAttribute('role', 'menu');
    panel.setAttribute('aria-label', 'Quantrinity account and apps');
    panel.hidden = true;

    var head = el('div', 'qa-head');
    var headAvatar = el('span', 'qa-avatar qa-avatar-lg', initialOf(label));
    headAvatar.setAttribute('aria-hidden', 'true');
    var who = el('div', 'qa-who');
    var nameNode = el('div', 'qa-name', label);
    var subNode = el('div', 'qa-sub', sub);
    who.appendChild(nameNode);
    who.appendChild(subNode);
    head.appendChild(headAvatar);
    head.appendChild(who);
    panel.appendChild(head);

    var appsLabel = el('div', 'qa-section-label', 'Quantrinity apps');
    panel.appendChild(appsLabel);

    var list = el('div', 'qa-apps');
    var items = [];
    APPS.forEach(function (app) {
      var link = el('a', 'qa-app qa-app-' + app.id);
      link.href = app.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.setAttribute('role', 'menuitem');
      if (app.current) link.setAttribute('aria-current', 'page');
      link.setAttribute('data-app', app.id);

      var mark = el('span', 'qa-app-mark', app.mark);
      mark.setAttribute('aria-hidden', 'true');
      var meta = el('span', 'qa-app-meta');
      var appName = el('span', 'qa-app-name', app.name);
      if (app.current) {
        var here = el('span', 'qa-here', "You're here");
        appName.appendChild(here);
      }
      var tag = el('span', 'qa-app-tag', app.tagline);
      meta.appendChild(appName);
      meta.appendChild(tag);
      link.appendChild(mark);
      link.appendChild(meta);
      list.appendChild(link);
      items.push(link);
    });
    panel.appendChild(list);

    var divider = el('div', 'qa-divider');
    divider.setAttribute('role', 'separator');
    panel.appendChild(divider);

    var signOut = el('button', 'qa-signout', 'Sign out');
    signOut.type = 'button';
    signOut.setAttribute('role', 'menuitem');
    signOut.setAttribute('data-qa-signout', '');
    panel.appendChild(signOut);
    items.push(signOut);

    var status = el('div', 'qa-status');
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    panel.appendChild(status);

    var pill = el('button', 'qa-pill');
    pill.type = 'button';
    pill.setAttribute('aria-haspopup', 'menu');
    pill.setAttribute('aria-expanded', 'false');
    pill.setAttribute('aria-controls', panel.id);
    pill.setAttribute('aria-label', 'Account menu — ' + label + (email ? ' (' + email + ')' : ''));

    var pillAvatar = el('span', 'qa-avatar', initialOf(label));
    pillAvatar.setAttribute('aria-hidden', 'true');
    var pillText = el('span', 'qa-pill-text', label);
    var badge = el('span', 'qa-badge');
    badge.setAttribute('aria-hidden', 'true');
    badge.hidden = true;
    var chev = el('span', 'qa-chev', '\u25BE');
    chev.setAttribute('aria-hidden', 'true');
    pill.appendChild(pillAvatar);
    pill.appendChild(pillText);
    pill.appendChild(badge);
    pill.appendChild(chev);
    pill.title = label + (sub ? ' · ' + sub : '');

    // Keep any unread count that a host/QA badge script attaches to the
    // account pill glued inside it (count rendered in the pill's own slot).
    function syncUnreadBadge() {
      var count = 0;
      var elWithBadge = document.querySelector('[data-quantos-unread], .qa-unread-count');
      if (elWithBadge) {
        var raw = elWithBadge.getAttribute('data-quantos-unread') || elWithBadge.textContent || '';
        count = parseInt(raw, 10) || 0;
        if (elWithBadge.classList && elWithBadge.classList.contains('qa-unread-count')) {
          elWithBadge.hidden = true;
        }
      }
      var num = Number(me.unread_count || me.unread || 0) || count;
      if (num > 0) {
        badge.textContent = num > 99 ? '99+' : String(num);
        badge.hidden = false;
        pill.setAttribute('data-unread', String(num));
        pill.setAttribute('aria-label', pill.getAttribute('aria-label') + ', ' + num + ' unread');
      } else {
        badge.hidden = true;
        badge.textContent = '';
        pill.removeAttribute('data-unread');
      }
    }
    syncUnreadBadge();

    root.appendChild(panel);
    root.appendChild(pill);
    document.body.appendChild(root);

    var open = false;
    var signingOut = false;

    function focusableItems() {
      return items.filter(function (node) {
        return !node.disabled && node.offsetParent !== null;
      });
    }

    function setOpen(next, focusFirst) {
      open = !!next;
      panel.hidden = !open;
      pill.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) {
        if (focusFirst) {
          var list0 = focusableItems();
          if (list0.length) list0[0].focus();
        }
      } else {
        pill.focus();
      }
    }

    pill.addEventListener('click', function () {
      setOpen(!open, false);
    });

    pill.addEventListener('keydown', function (event) {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (!open) {
          setOpen(true, true);
        }
      }
    });

    panel.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        setOpen(false, false);
        return;
      }
      if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp' && event.key !== 'Home' && event.key !== 'End') {
        return;
      }
      var nodes = focusableItems();
      if (!nodes.length) return;
      var index = nodes.indexOf(document.activeElement);
      if (event.key === 'Home') index = 0;
      else if (event.key === 'End') index = nodes.length - 1;
      else if (event.key === 'ArrowDown') index = index < 0 ? 0 : (index + 1) % nodes.length;
      else index = index < 0 ? nodes.length - 1 : (index - 1 + nodes.length) % nodes.length;
      event.preventDefault();
      nodes[index].focus();
    });

    function onDocPointer(event) {
      if (open && !root.contains(event.target)) setOpen(false, false);
    }
    function onDocKey(event) {
      if (open && event.key === 'Escape') {
        setOpen(false, false);
      }
    }
    document.addEventListener('pointerdown', onDocPointer, true);
    document.addEventListener('keydown', onDocKey, true);

    signOut.addEventListener('click', function () {
      if (signingOut) return;
      signingOut = true;
      signOut.disabled = true;
      signOut.textContent = 'Signing out\u2026';
      status.textContent = '';
      var done = function () {
        window.location.assign('/login');
      };
      try {
        fetch('/auth/logout', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { Accept: 'text/html, application/json' }
        })
          .then(function () {
            done();
          })
          .catch(function () {
            signingOut = false;
            signOut.disabled = false;
            signOut.textContent = 'Sign out';
            status.textContent = "Couldn't sign out. Check your connection and try again.";
          });
      } catch (err) {
        signingOut = false;
        signOut.disabled = false;
        signOut.textContent = 'Sign out';
        status.textContent = "Couldn't sign out. Check your connection and try again.";
      }
    });
  }

  function boot() {
    if (!document.body) return;
    try {
      fetch('/api/auth/me', {
        method: 'GET',
        credentials: 'same-origin',
        headers: { Accept: 'application/json' }
      })
        .then(function (res) {
          if (!res || !res.ok) return null;
          var type = (res.headers && res.headers.get('content-type')) || '';
          if (type.indexOf('application/json') === -1) return null;
          return res.json().catch(function () {
            return null;
          });
        })
        .then(function (me) {
          if (!me || typeof me !== 'object') return;
          if (me.provider === 'loopback' || me.user_id === 'local') return;
          if (!me.email && !me.display_name && !me.user_id) return;
          render(me);
        })
        .catch(function () {
          /* signed out or unreachable — stay invisible */
        });
    } catch (err) {
      /* stay invisible */
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot, { once: true });
  } else {
    boot();
  }
})();
