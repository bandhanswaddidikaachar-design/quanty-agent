"""Server-rendered /login page (no React, no SPA bundle, no injected token).

Providers come from the registry; an OAuth provider renders an anchor to
``/auth/login?provider=<name>``, a ``supports_password`` provider renders a
credential form wired by :data:`_PASSWORD_FORM_SCRIPT`. Styling is the brand v2 login split layout (Orbit Q mark + wordmark, dark
aurora backdrop, QuantID explainer, ecosystem strip); Oswald and Mona Sans
load from Google Fonts and fall back to the system sans when it is unreachable.

The ``class="provider-btn"`` anchor is test-stable: the suite extracts its
href to walk the OAuth flow.
"""
from __future__ import annotations

import html
from urllib.parse import quote, urlencode

from hermes_cli.dashboard_auth.registry import list_interactive_entries, list_session_providers

# Placeholders ``__PROVIDER_BUTTONS__`` / ``__PASSWORD_SCRIPT__`` are filled with
# ``str.replace`` (the CSS braces are literal).
_LOGIN_HTML_TEMPLATE = """\
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark">
<meta name="theme-color" content="#070812">
<link rel="icon" type="image/x-icon" href="/favicon.ico">
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Mona+Sans:wght@200..900&amp;family=Oswald:wght@200..700&amp;display=swap">
<title>Sign in — Quanty</title>
<style>
  :root {
    --bg: #070812;
    --panel: rgba(17, 19, 42, .78);
    --panel-solid: #10122A;
    --line: rgba(155, 140, 255, .22);
    --line-strong: rgba(155, 140, 255, .42);
    --ink: #F5F6FF;
    --muted: #A6AAC9;
    --dim: #7E83A8;
    --violet: #7B61FF;
    --iris: #9B8CFF;
    --cyan: #22D3EE;
    --ice: #67E8F9;
    --ember: #FF7A59;
    --ember-light: #FFB07A;
    --rose: #FF5C7A;
    --grad: linear-gradient(120deg, #67E8F9 0%, #7B61FF 48%, #FF7A59 100%);
    --grad-cta: linear-gradient(120deg, #8B72FF 0%, #6D5BFF 45%, #22B8D9 100%);
    --radius: 22px;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; min-height: 100%; }
  html { background: var(--bg); }
  body {
    min-height: 100vh; min-height: 100dvh;
    background: var(--bg); color: var(--ink);
    font-family: "Mona Sans", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    -webkit-font-smoothing: antialiased; -moz-osx-font-smoothing: grayscale;
    display: flex; flex-direction: column; overflow-x: hidden;
  }
  a { color: inherit; }
  ::selection { background: rgba(123, 97, 255, .45); }
  :focus-visible { outline: 2px solid var(--ice); outline-offset: 3px; border-radius: 10px; }

  /* ---------- backdrop ---------- */
  .aurora { position: fixed; inset: 0; pointer-events: none; z-index: 0; overflow: hidden; }
  .aurora::before {
    content: ""; position: absolute; inset: 0;
    background:
      radial-gradient(820px 560px at 8% -6%, rgba(123, 97, 255, .30), transparent 62%),
      radial-gradient(700px 520px at 96% 16%, rgba(34, 211, 238, .14), transparent 64%),
      radial-gradient(680px 520px at 12% 108%, rgba(255, 122, 89, .14), transparent 62%),
      radial-gradient(900px 600px at 78% 108%, rgba(123, 97, 255, .18), transparent 66%);
  }
  .aurora::after {
    content: ""; position: absolute; inset: 0;
    background-image: radial-gradient(rgba(155, 140, 255, .16) 1px, transparent 1.4px);
    background-size: 26px 26px;
    mask-image: radial-gradient(ellipse 78% 72% at 50% 42%, #000 10%, transparent 78%);
    -webkit-mask-image: radial-gradient(ellipse 78% 72% at 50% 42%, #000 10%, transparent 78%);
    opacity: .55;
  }
  .orbit-deco { position: absolute; left: -150px; top: 50%; width: 720px; height: 720px; transform: translateY(-52%); opacity: .5; }
  .orbit-deco ellipse { fill: none; stroke: url(#orb); stroke-width: 1.4; }
  .noise { position: absolute; inset: 0; opacity: .035; mix-blend-mode: overlay;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='160' height='160' filter='url(%23n)' opacity='.7'/%3E%3C/svg%3E"); }

  /* ---------- shell ---------- */
  .topbar { position: relative; z-index: 2; display: flex; align-items: center; justify-content: space-between; padding: 26px 44px 0; }
  .brand-lockup { display: inline-flex; align-items: center; gap: 11px; text-decoration: none; }
  .brand-lockup .qmark { width: 34px; height: 34px; display: block; border-radius: 9px; }
  .brand-lockup .qword { height: 22px; width: auto; display: block; }
  .top-tag { display: inline-flex; align-items: center; gap: 8px; font: 600 12px/1 "Mona Sans", sans-serif; letter-spacing: .12em; text-transform: uppercase; color: var(--muted); }
  .top-tag i { width: 7px; height: 7px; border-radius: 50%; background: var(--cyan); box-shadow: 0 0 14px var(--cyan); }

  .shell { position: relative; z-index: 2; flex: 1; width: min(1220px, 100%); margin: 0 auto; padding: 30px 44px 18px; display: grid; grid-template-columns: minmax(0, 1.08fr) minmax(380px, 460px); gap: 64px; align-items: center; }

  /* ---------- pitch ---------- */
  .pitch { display: flex; flex-direction: column; gap: 22px; padding: 10px 0; }
  .pill { align-self: flex-start; display: inline-flex; align-items: center; gap: 9px; padding: 8px 14px 8px 10px; border-radius: 999px; background: rgba(123, 97, 255, .12); border: 1px solid var(--line); font: 600 12px/1 "Mona Sans", sans-serif; letter-spacing: .10em; text-transform: uppercase; color: #C9C2FF; }
  .pill .spark { width: 18px; height: 18px; border-radius: 50%; background: radial-gradient(circle at 35% 30%, #FFE1C8, var(--ember) 58%, var(--rose)); box-shadow: 0 0 16px rgba(255, 122, 89, .55); }
  .hero { display: flex; align-items: center; gap: 22px; }
  .hero .qmark { width: 92px; height: 92px; flex: none; filter: drop-shadow(0 22px 46px rgba(123, 97, 255, .42)); }
  .hero .qword { height: 66px; width: auto; display: block; }
  .pitch h1 { margin: 2px 0 0; font: 600 clamp(38px, 4.4vw, 58px)/1.02 "Oswald", sans-serif; letter-spacing: .005em; text-transform: uppercase; }
  .pitch h1 .grad { background: var(--grad); -webkit-background-clip: text; background-clip: text; color: transparent; }
  .lede { margin: 0; max-width: 540px; color: var(--muted); font-size: 16px; line-height: 1.62; }
  .lede strong { color: var(--ink); font-weight: 600; }
  .lede-short { display: none; }
  .features { list-style: none; margin: 6px 0 0; padding: 0; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; max-width: 580px; }
  .features li { display: flex; flex-direction: column; gap: 8px; padding: 14px 14px 13px; border-radius: 16px; background: rgba(16, 18, 42, .58); border: 1px solid rgba(155, 140, 255, .16); }
  .features .fic { width: 26px; height: 26px; display: grid; place-items: center; border-radius: 8px; background: rgba(123, 97, 255, .16); color: var(--ice); }
  .features .fic svg { width: 15px; height: 15px; display: block; }
  .features b { font: 600 13px/1.25 "Mona Sans", sans-serif; color: var(--ink); }
  .features span { font-size: 11.5px; line-height: 1.45; color: var(--dim); }

  /* ---------- auth card ---------- */
  .auth { display: flex; flex-direction: column; gap: 16px; }
  .card { position: relative; border-radius: 26px; padding: 34px 34px 28px; background: linear-gradient(180deg, rgba(23, 26, 56, .88), rgba(12, 14, 32, .92)); border: 1px solid var(--line); box-shadow: 0 34px 90px rgba(0, 0, 0, .55), inset 0 1px 0 rgba(255, 255, 255, .06); backdrop-filter: blur(18px); }
  .card::before { content: ""; position: absolute; inset: -1px; border-radius: 27px; padding: 1px; background: linear-gradient(135deg, rgba(103, 232, 249, .55), rgba(123, 97, 255, .18) 38%, transparent 62%, rgba(255, 122, 89, .40)); -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0); -webkit-mask-composite: xor; mask-composite: exclude; pointer-events: none; }
  .eyebrow { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
  .eyebrow .k { font: 700 11px/1 "Mona Sans", sans-serif; letter-spacing: .22em; text-transform: uppercase; color: var(--ice); }
  .eyebrow .secure { display: inline-flex; align-items: center; gap: 6px; font: 600 11px/1 "Mona Sans", sans-serif; color: var(--dim); }
  .eyebrow .secure svg { width: 12px; height: 12px; }
  .card h2 { margin: 0 0 8px; font: 600 32px/1.12 "Mona Sans", sans-serif; letter-spacing: -.015em; }
  .card .sub { margin: 0 0 22px; color: var(--muted); font-size: 14.5px; line-height: 1.55; }
  .cta { display: flex; align-items: center; gap: 12px; width: 100%; padding: 16px 18px; border-radius: 15px; background: var(--grad-cta); color: #fff; text-decoration: none; font: 650 15.5px/1 "Mona Sans", sans-serif; letter-spacing: .005em; box-shadow: 0 14px 34px rgba(109, 91, 255, .42), inset 0 1px 0 rgba(255, 255, 255, .28); transition: transform .16s ease, box-shadow .16s ease, filter .16s ease; }
  .cta:hover { transform: translateY(-1px); filter: brightness(1.07); box-shadow: 0 18px 42px rgba(109, 91, 255, .52), inset 0 1px 0 rgba(255, 255, 255, .3); }
  .cta:active { transform: translateY(0); }
  .cta .id-badge { width: 28px; height: 28px; flex: none; display: grid; place-items: center; border-radius: 9px; background: rgba(255, 255, 255, .16); border: 1px solid rgba(255, 255, 255, .24); }
  .cta .id-badge svg { width: 16px; height: 16px; display: block; }
  .cta .arrow { margin-left: auto; opacity: .85; width: 18px; height: 18px; }
  .divider { display: flex; align-items: center; gap: 12px; margin: 20px 0 14px; color: var(--dim); font: 600 11px/1 "Mona Sans", sans-serif; letter-spacing: .14em; text-transform: uppercase; }
  .divider::before, .divider::after { content: ""; height: 1px; flex: 1; background: linear-gradient(90deg, transparent, var(--line)); }
  .divider::after { background: linear-gradient(90deg, var(--line), transparent); }
  .points { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
  .points li { display: flex; gap: 10px; align-items: flex-start; font-size: 13px; line-height: 1.45; color: var(--muted); }
  .points .tick { width: 18px; height: 18px; flex: none; margin-top: 1px; border-radius: 50%; display: grid; place-items: center; background: rgba(34, 211, 238, .12); color: var(--cyan); }
  .points .tick svg { width: 10px; height: 10px; }
  .points b { color: var(--ink); font-weight: 600; }
  .fine { margin: 20px 0 0; padding-top: 16px; border-top: 1px solid rgba(155, 140, 255, .14); font-size: 12px; line-height: 1.55; color: var(--dim); }
  .fine a, .legal a, .help a { color: #C9C2FF; text-decoration: none; border-bottom: 1px solid rgba(155, 140, 255, .35); }
  .fine a:hover, .legal a:hover, .help a:hover { color: #fff; border-color: var(--ice); }
  .trust { display: flex; align-items: center; justify-content: center; gap: 8px; color: var(--dim); font-size: 12px; text-align: center; }
  .trust svg { width: 13px; height: 13px; flex: none; }
  .help { text-align: center; font-size: 12.5px; color: var(--muted); }

  /* ---------- footer / ecosystem ---------- */
  .foot { position: relative; z-index: 2; width: min(1220px, 100%); margin: 0 auto; padding: 8px 44px 26px; display: flex; align-items: center; justify-content: space-between; gap: 20px; flex-wrap: wrap; }
  .ecosystem { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .eco-label { font: 600 11px/1 "Mona Sans", sans-serif; letter-spacing: .16em; text-transform: uppercase; color: var(--dim); margin-right: 6px; }
  .eco { display: inline-flex; align-items: center; gap: 8px; padding: 7px 12px 7px 7px; border-radius: 999px; background: rgba(16, 18, 42, .68); border: 1px solid rgba(155, 140, 255, .18); text-decoration: none; color: var(--muted); font: 600 12.5px/1 "Mona Sans", sans-serif; transition: border-color .15s ease, color .15s ease, transform .15s ease, background .15s ease; }
  .eco:hover { color: var(--ink); border-color: var(--line-strong); background: rgba(26, 30, 62, .85); transform: translateY(-1px); }
  .eco .dot { width: 22px; height: 22px; border-radius: 7px; display: grid; place-items: center; color: #fff; font: 700 10px/1 "Mona Sans", sans-serif; letter-spacing: 0; }
  .eco .dot svg { width: 13px; height: 13px; display: block; }
  .eco-mail .dot { background: linear-gradient(135deg, #2B7FFF, #22D3EE); }
  .eco-git .dot { background: linear-gradient(135deg, #7B61FF, #A855F7); }
  .eco-zing .dot { background: linear-gradient(135deg, #FF7A59, #FF5C7A); }
  .eco-cooks .dot { background: linear-gradient(135deg, #F59E0B, #34D399); }
  .eco-quanty { color: var(--ink); border-color: rgba(103, 232, 249, .38); background: rgba(24, 28, 60, .85); }
  .eco-quanty .dot { background: linear-gradient(135deg, #22D3EE, #7B61FF 55%, #FF7A59); }
  .eco-quanty .dot svg { width: 14px; height: 14px; }
  .eco .active-tag { font: 700 9px/1 "Mona Sans", sans-serif; letter-spacing: .12em; text-transform: uppercase; color: #07130E; background: linear-gradient(135deg, #6EE7B7, #22D3EE); padding: 3px 6px; border-radius: 999px; }
  .legal { display: flex; align-items: center; gap: 16px; font-size: 12.5px; color: var(--dim); flex-wrap: wrap; }
  .legal .copy { color: var(--dim); }

  /* ---------- mobile ---------- */

  /* ---------- provider buttons (server-rendered from the provider loop) ---------- */
  .provider-list { display: grid; gap: 12px; }
  .provider-btn { position: relative; display: flex; align-items: center; justify-content: center; gap: 10px; width: 100%; padding: 16px 18px; border-radius: 15px; background: var(--grad-cta); color: #fff; text-decoration: none; font: 650 15.5px/1 "Mona Sans", system-ui, sans-serif; letter-spacing: .005em; border: 1px solid rgba(255, 255, 255, .14); cursor: pointer; box-shadow: 0 14px 34px rgba(109, 91, 255, .42), inset 0 1px 0 rgba(255, 255, 255, .28); transition: transform .16s ease, box-shadow .16s ease, filter .16s ease; }
  .provider-btn:hover { transform: translateY(-1px); filter: brightness(1.07); box-shadow: 0 18px 42px rgba(109, 91, 255, .52), inset 0 1px 0 rgba(255, 255, 255, .3); }
  .provider-btn:active { transform: translateY(0); }
  .provider-btn:focus-visible { outline: 2px solid var(--ice); outline-offset: 3px; }
  .provider-list > a.provider-btn::before { content: ""; width: 28px; height: 28px; flex: none; border-radius: 9px; background: rgba(255, 255, 255, .16) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23fff' stroke-width='2.1' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M12 3 4.5 6v6c0 4.6 3.2 7.7 7.5 9 4.3-1.3 7.5-4.4 7.5-9V6L12 3Z'/%3E%3Cpath d='m9 12 2.2 2.2L15.2 10'/%3E%3C/svg%3E") center / 16px 16px no-repeat; border: 1px solid rgba(255, 255, 255, .24); }
  .provider-list > a.provider-btn::after { content: ""; position: absolute; right: 18px; width: 18px; height: 18px; background: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23fff' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M5 12h14'/%3E%3Cpath d='m13 6 6 6-6 6'/%3E%3C/svg%3E") center / 18px 18px no-repeat; opacity: .85; }

  /* ---------- password provider form (supports_password providers) ---------- */
  .provider-form { display: grid; gap: 12px; text-align: left; }
  .provider-form .form-title { font: 600 11px/1 "Mona Sans", system-ui, sans-serif; letter-spacing: .16em; text-transform: uppercase; color: var(--ice); }
  .provider-form .field { display: grid; gap: 6px; }
  .provider-form .field-label { font: 600 11px/1 "Mona Sans", system-ui, sans-serif; letter-spacing: .12em; text-transform: uppercase; color: var(--dim); }
  .provider-form .field-input { width: 100%; padding: 12px 13px; border-radius: 12px; background: rgba(7, 8, 18, .72); border: 1px solid var(--line); color: var(--ink); font: 500 14.5px/1.2 "Mona Sans", system-ui, sans-serif; }
  .provider-form .field-input:focus-visible { outline: none; border-color: var(--ice); box-shadow: 0 0 0 3px rgba(103, 232, 249, .18); }
  .provider-form .form-error { color: #FF8A9B; font-size: 12.5px; line-height: 1.45; }
  .provider-form button.provider-btn { margin-top: 2px; }

  @media (max-width: 960px) {
    .topbar { padding: 16px 20px 0; }
    .top-tag { display: none; }
    .brand-lockup .qmark { width: 28px; height: 28px; }
    .brand-lockup .qword { height: 18px; }
    .shell { grid-template-columns: 1fr; gap: 14px; padding: 10px 20px 4px; align-items: start; }
    .pitch { gap: 10px; padding: 0; }
    .pill { padding: 6px 11px 6px 7px; font-size: 10.5px; }
    .pill .spark { width: 15px; height: 15px; }
    .hero { gap: 12px; }
    .hero .qmark { width: 48px; height: 48px; }
    .hero .qword { height: 34px; }
    .pitch h1 { font-size: 29px; line-height: 1.0; margin-top: 0; }
    .lede { font-size: 13.5px; line-height: 1.45; }
    .lede-long { display: none; }
    .lede-short { display: block; }
    .features { display: none; }
    .orbit-deco { display: none; }
    .card { padding: 18px 18px 16px; border-radius: 20px; }
    .eyebrow { margin-bottom: 10px; }
    .card h2 { font-size: 22px; margin-bottom: 6px; }
    .card .sub { font-size: 13px; line-height: 1.48; margin-bottom: 12px; }
    .cta { padding: 13px 14px; font-size: 14.5px; border-radius: 13px; }
    .provider-btn { padding: 13px 14px; font-size: 14.5px; border-radius: 13px; }
    .provider-list > a.provider-btn::before { width: 25px; height: 25px; }
    .cta .id-badge { width: 25px; height: 25px; }
    .divider, .points { display: none; }
    .fine { margin-top: 12px; padding-top: 11px; font-size: 11.5px; line-height: 1.5; }
    .auth { gap: 10px; }
    .trust { font-size: 11px; }
    .help { font-size: 11.5px; }
    .foot { padding: 4px 20px calc(10px + env(safe-area-inset-bottom, 0px)); flex-direction: column; align-items: stretch; gap: 8px; }
    .ecosystem { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
    .eco-label { grid-column: 1 / -1; margin: 0; font-size: 10px; }
    .eco { justify-content: flex-start; padding: 6px 9px 6px 6px; font-size: 12px; gap: 7px; }
    .eco .dot { width: 20px; height: 20px; border-radius: 6px; }
    .eco-quanty { grid-column: 1 / -1; }
    .legal { justify-content: center; gap: 8px 16px; font-size: 11.5px; }
  }
  @media (max-width: 960px) and (max-height: 700px) {
    .pitch .lede-short { display: none; }
    .shell { gap: 12px; padding-top: 8px; }
  }
  @media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }
</style>
</head>
<body>
  <div class="aurora" aria-hidden="true">
    <svg class="orbit-deco" viewBox="0 0 720 720" fill="none">
      <defs>
        <linearGradient id="orb" x1="60" y1="80" x2="660" y2="640" gradientUnits="userSpaceOnUse">
          <stop offset="0" stop-color="#67E8F9" stop-opacity=".0"/>
          <stop offset=".35" stop-color="#7B61FF" stop-opacity=".55"/>
          <stop offset=".7" stop-color="#22D3EE" stop-opacity=".35"/>
          <stop offset="1" stop-color="#FF7A59" stop-opacity="0"/>
        </linearGradient>
      </defs>
      <ellipse cx="360" cy="360" rx="300" ry="300" transform="rotate(-18 360 360)"/>
      <ellipse cx="360" cy="360" rx="248" ry="248" transform="rotate(-18 360 360)" opacity=".7"/>
      <ellipse cx="360" cy="360" rx="336" ry="200" transform="rotate(-32 360 360)" opacity=".6"/>
      <circle cx="588" cy="212" r="5" fill="#FFB07A"/>
      <circle cx="184" cy="474" r="3.5" fill="#67E8F9"/>
    </svg>
    <div class="noise"></div>
  </div>

  <header class="topbar">
    <a class="brand-lockup" href="/" aria-label="Quanty home">
      <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" class="qmark" aria-hidden="true" role="img" aria-label="Quanty concept A — Quantum orbit Q with free-fall slash">
  <defs>

    <linearGradient id="i1-bg" x1="56" y1="24" x2="460" y2="492" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#13162E"/>
      <stop offset=".55" stop-color="#0C0E20"/>
      <stop offset="1" stop-color="#070812"/>
    </linearGradient>
    <radialGradient id="i1-glow-ember" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(112 436) rotate(-28) scale(320 250)">
      <stop offset="0" stop-color="#FF7A59" stop-opacity=".34"/>
      <stop offset="1" stop-color="#FF7A59" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="i1-glow-cyan" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(424 84) scale(230)">
      <stop offset="0" stop-color="#22D3EE" stop-opacity=".24"/>
      <stop offset="1" stop-color="#22D3EE" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="i1-ring" x1="136" y1="128" x2="364" y2="352" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#22D3EE"/>
      <stop offset=".48" stop-color="#7B61FF"/>
      <stop offset="1" stop-color="#A78BFA"/>
    </linearGradient>
    <linearGradient id="i1-slash" x1="300" y1="300" x2="384" y2="384" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#FFC29A"/>
      <stop offset=".45" stop-color="#FF7A59"/>
      <stop offset="1" stop-color="#FF5C7A"/>
    </linearGradient>
    <linearGradient id="i1-star" x1="384" y1="86" x2="436" y2="138" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#FFFFFF"/>
      <stop offset="1" stop-color="#67E8F9"/>
    </linearGradient>
  </defs>
  <rect class="qmark" aria-hidden="true" rx="116" fill="url(#i1-bg)"/>
  <rect class="qmark" aria-hidden="true" rx="116" fill="url(#i1-glow-ember)"/>
  <rect class="qmark" aria-hidden="true" rx="116" fill="url(#i1-glow-cyan)"/>  <rect x="1" y="1" width="510" height="510" rx="115" fill="none" stroke="#FFFFFF" stroke-opacity=".08" stroke-width="2"/>

  <path d="M 260.4 338.4 A 106 106 0 1 1 343.9 263.2" fill="none" stroke="url(#i1-ring)" stroke-width="46" stroke-linecap="round"/>
  <path d="M 300 300 L 384 384" fill="none" stroke="url(#i1-slash)" stroke-width="46" stroke-linecap="round"/>
  <circle cx="408" cy="408" r="15" fill="#FFD8BF"/>
  <path d="M 410 86 Q 415.2 106.8 436 112 Q 415.2 117.2 410 138 Q 404.8 117.2 384 112 Q 404.8 106.8 410 86 Z" fill="url(#i1-star)"/>
</svg>
      <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2982 1024" role="img" aria-label="Quanty" class="qword">
  <defs>
    <linearGradient id="w1-qw-q" x1="0" y1="30" x2="576" y2="1000" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#22D3EE"/>
      <stop offset=".5" stop-color="#7B61FF"/>
      <stop offset="1" stop-color="#FF7A59"/>
    </linearGradient>
    <linearGradient id="w1-qw-dot" x1="2886" y1="710" x2="2974" y2="796" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#FFB07A"/>
      <stop offset="1" stop-color="#FF5C7A"/>
    </linearGradient>
  </defs>
  <g fill="#F5F6FF" fill-rule="nonzero">
      <path fill="url(#w1-qw-q)" transform="translate(0 840) scale(1 -1)" d="M466.484375 -160.064453125Q443.419921875 -149.212890625 413.3779296875 -125.9677734375Q383.3359375 -102.72265625 354.326171875 -72.1162109375Q325.31640625 -41.509765625 304.7421875 -10.361328125Q300.7421875 -11.361328125 296.529296875 -11.361328125Q292.31640625 -11.361328125 287.31640625 -11.361328125Q198.232421875 -11.361328125 146.083984375 20.638671875Q93.935546875 52.638671875 71.361328125 112.5322265625Q48.787109375 172.42578125 48.787109375 254.787109375V557.064453125Q48.787109375 640.212890625 71.4677734375 698.8935546875Q94.1484375 757.57421875 146.1904296875 788.861328125Q198.232421875 820.1484375 287.31640625 820.1484375Q377.1875 820.1484375 429.623046875 788.7548828125Q482.05859375 757.361328125 504.7392578125 698.787109375Q527.419921875 640.212890625 527.419921875 557.064453125V254.57421875Q527.419921875 197.1484375 516.6005859375 150.6162109375Q505.78125 104.083984375 481.7490234375 69.9775390625Q457.716796875 35.87109375 417.865234375 16.296875Q430.65234375 2.083984375 444.65234375 -12.0546875Q458.65234375 -26.193359375 472.65234375 -38.2255859375Q486.65234375 -50.2578125 500.2265625 -57.68359375ZM287.31640625 107.548828125Q319.1484375 107.548828125 334.27734375 122.5068359375Q349.40625 137.46484375 354.2578125 161.9130859375Q359.109375 186.361328125 359.109375 214.044921875V596.59375Q359.109375 625.064453125 354.2578125 648.90625Q349.40625 672.748046875 334.27734375 687.4931640625Q319.1484375 702.23828125 287.31640625 702.23828125Q255.697265625 702.23828125 240.85546875 687.4931640625Q226.013671875 672.748046875 221.5556640625 648.90625Q217.09765625 625.064453125 217.09765625 596.59375V214.044921875Q217.09765625 186.361328125 221.5556640625 161.9130859375Q226.013671875 137.46484375 240.85546875 122.5068359375Q255.697265625 107.548828125 287.31640625 107.548828125Z"/>
      <path transform="translate(590 840) scale(1 -1)" d="M149.59375 -9.57421875Q114.806640625 -9.57421875 91.4775390625 8.0322265625Q68.1484375 25.638671875 57.1064453125 55.787109375Q46.064453125 85.935546875 46.064453125 121.806640625V578H197.142578125V143.57421875Q197.142578125 120.4453125 204.9619140625 107.66796875Q212.78125 94.890625 233.697265625 94.890625Q246.1875 94.890625 259.7841796875 101.455078125Q273.380859375 108.01953125 287.4453125 116.72265625V578H437.736328125V0H287.4453125V53.8515625Q257.083984375 25.27734375 222.37109375 7.8515625Q187.658203125 -9.57421875 149.59375 -9.57421875Z"/>
      <path transform="translate(1094 840) scale(1 -1)" d="M151.232421875 -9.57421875Q109.361328125 -9.57421875 80.212890625 11.1064453125Q51.064453125 31.787109375 36.064453125 63.861328125Q21.064453125 95.935546875 21.064453125 129.935546875Q21.064453125 183.935546875 41.8193359375 220.935546875Q62.57421875 257.935546875 96.8291015625 283.0419921875Q131.083984375 308.1484375 172.9775390625 325.9677734375Q214.87109375 343.787109375 256.935546875 358.638671875V413.01953125Q256.935546875 432.27734375 253.72265625 446.2255859375Q250.509765625 460.173828125 242.3388671875 467.73828125Q234.16796875 475.302734375 217.826171875 475.302734375Q202.123046875 475.302734375 193.345703125 468.451171875Q184.568359375 461.599609375 180.9296875 449.396484375Q177.291015625 437.193359375 176.50390625 421.638671875L173.35546875 382.40625L31.1484375 387.98046875Q35.509765625 490.27734375 84.2001953125 538.92578125Q132.890625 587.57421875 231.123046875 587.57421875Q318.697265625 587.57421875 360.6005859375 539.3935546875Q402.50390625 491.212890625 402.50390625 411.658203125V142.935546875Q402.50390625 108.8515625 404.00390625 82.27734375Q405.50390625 55.703125 408.00390625 35.3837890625Q410.50390625 15.064453125 412.50390625 0H276.72265625Q273.72265625 21.509765625 269.6162109375 47.9775390625Q265.509765625 74.4453125 263.509765625 82.638671875Q253.509765625 47.064453125 225.796875 18.7451171875Q198.083984375 -9.57421875 151.232421875 -9.57421875ZM205.826171875 96.59375Q217.103515625 96.59375 226.7744140625 101.658203125Q236.4453125 106.72265625 244.296875 114.6806640625Q252.1484375 122.638671875 256.935546875 129.638671875V288.916015625Q235.87109375 276.490234375 217.806640625 263.6708984375Q199.7421875 250.8515625 186.7841796875 235.7451171875Q173.826171875 220.638671875 166.6875 202.712890625Q159.548828125 184.787109375 159.548828125 162.1484375Q159.548828125 131.87109375 171.76171875 114.232421875Q183.974609375 96.59375 205.826171875 96.59375Z"/>
      <path transform="translate(1557 840) scale(1 -1)" d="M51.638671875 0V578H202.716796875V520.212890625Q234.078125 551.1484375 268.6845703125 569.361328125Q303.291015625 587.57421875 342.142578125 587.57421875Q377.9296875 587.57421875 400.365234375 569.9677734375Q422.80078125 552.361328125 433.8427734375 522.6064453125Q444.884765625 492.8515625 444.884765625 456.193359375V0H294.59375V431.490234375Q294.59375 454.619140625 287.16796875 466.896484375Q279.7421875 479.173828125 258.826171875 479.173828125Q247.123046875 479.173828125 232.345703125 472.609375Q217.568359375 466.044921875 202.716796875 454.98046875V0Z"/>
      <path transform="translate(2064 840) scale(1 -1)" d="M226.890625 -6.42578125Q166.1484375 -6.42578125 132.7451171875 12.1484375Q99.341796875 30.72265625 86.0546875 66.0517578125Q72.767578125 101.380859375 72.767578125 151.251953125V478.6640625H15.703125V578H72.767578125V752.509765625H225.419921875V578H309.76171875V478.6640625H225.419921875V165.3359375Q225.419921875 138.419921875 239.1748046875 126.6748046875Q252.9296875 114.9296875 276.845703125 114.9296875Q288.78125 114.9296875 299.6748046875 116.3232421875Q310.568359375 117.716796875 319.78125 118.716796875V1.1484375Q305.291015625 -1.064453125 279.6328125 -3.7451171875Q253.974609375 -6.42578125 226.890625 -6.42578125Z"/>
      <path transform="translate(2420 840) scale(1 -1)" d="M62.31640625 -163.103515625V-56.703125Q95.01953125 -56.703125 116.0517578125 -52.8095703125Q137.083984375 -48.916015625 147.4775390625 -38.2353515625Q157.87109375 -27.5546875 157.87109375 -8.98046875Q157.87109375 6.31640625 151.658203125 32.2001953125Q145.4453125 58.083984375 136.658203125 89.935546875L4.916015625 578H148.3359375L222.400390625 223.13671875L281.658203125 578H425.865234375L291.80078125 -17.83203125Q279.65234375 -74 252.50390625 -105.583984375Q225.35546875 -137.16796875 185.494140625 -150.1357421875Q145.6328125 -163.103515625 94.20703125 -163.103515625Z"/>
  </g>
  <circle cx="2930" cy="766" r="46" fill="url(#w1-qw-dot)"/>
</svg>
    </a>
    <span class="top-tag"><i></i> QuantOS · One account, every app</span>
  </header>

  <main>
  <div class="shell">
    <section class="pitch" aria-labelledby="pitch-title">
      <span class="pill"><span class="spark" aria-hidden="true"></span> QuantID · Single sign-on</span>
      <div class="hero">
        <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" class="qmark" aria-hidden="true" role="img" aria-label="Quanty concept A — Quantum orbit Q with free-fall slash">
  <defs>

    <linearGradient id="i2-bg" x1="56" y1="24" x2="460" y2="492" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#13162E"/>
      <stop offset=".55" stop-color="#0C0E20"/>
      <stop offset="1" stop-color="#070812"/>
    </linearGradient>
    <radialGradient id="i2-glow-ember" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(112 436) rotate(-28) scale(320 250)">
      <stop offset="0" stop-color="#FF7A59" stop-opacity=".34"/>
      <stop offset="1" stop-color="#FF7A59" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="i2-glow-cyan" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(424 84) scale(230)">
      <stop offset="0" stop-color="#22D3EE" stop-opacity=".24"/>
      <stop offset="1" stop-color="#22D3EE" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="i2-ring" x1="136" y1="128" x2="364" y2="352" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#22D3EE"/>
      <stop offset=".48" stop-color="#7B61FF"/>
      <stop offset="1" stop-color="#A78BFA"/>
    </linearGradient>
    <linearGradient id="i2-slash" x1="300" y1="300" x2="384" y2="384" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#FFC29A"/>
      <stop offset=".45" stop-color="#FF7A59"/>
      <stop offset="1" stop-color="#FF5C7A"/>
    </linearGradient>
    <linearGradient id="i2-star" x1="384" y1="86" x2="436" y2="138" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#FFFFFF"/>
      <stop offset="1" stop-color="#67E8F9"/>
    </linearGradient>
  </defs>
  <rect class="qmark" aria-hidden="true" rx="116" fill="url(#i2-bg)"/>
  <rect class="qmark" aria-hidden="true" rx="116" fill="url(#i2-glow-ember)"/>
  <rect class="qmark" aria-hidden="true" rx="116" fill="url(#i2-glow-cyan)"/>  <rect x="1" y="1" width="510" height="510" rx="115" fill="none" stroke="#FFFFFF" stroke-opacity=".08" stroke-width="2"/>

  <path d="M 260.4 338.4 A 106 106 0 1 1 343.9 263.2" fill="none" stroke="url(#i2-ring)" stroke-width="46" stroke-linecap="round"/>
  <path d="M 300 300 L 384 384" fill="none" stroke="url(#i2-slash)" stroke-width="46" stroke-linecap="round"/>
  <circle cx="408" cy="408" r="15" fill="#FFD8BF"/>
  <path d="M 410 86 Q 415.2 106.8 436 112 Q 415.2 117.2 410 138 Q 404.8 117.2 384 112 Q 404.8 106.8 410 86 Z" fill="url(#i2-star)"/>
</svg>
        <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2982 1024" role="img" aria-label="Quanty" class="qword">
  <defs>
    <linearGradient id="w2-qw-q" x1="0" y1="30" x2="576" y2="1000" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#22D3EE"/>
      <stop offset=".5" stop-color="#7B61FF"/>
      <stop offset="1" stop-color="#FF7A59"/>
    </linearGradient>
    <linearGradient id="w2-qw-dot" x1="2886" y1="710" x2="2974" y2="796" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#FFB07A"/>
      <stop offset="1" stop-color="#FF5C7A"/>
    </linearGradient>
  </defs>
  <g fill="#F5F6FF" fill-rule="nonzero">
      <path fill="url(#w2-qw-q)" transform="translate(0 840) scale(1 -1)" d="M466.484375 -160.064453125Q443.419921875 -149.212890625 413.3779296875 -125.9677734375Q383.3359375 -102.72265625 354.326171875 -72.1162109375Q325.31640625 -41.509765625 304.7421875 -10.361328125Q300.7421875 -11.361328125 296.529296875 -11.361328125Q292.31640625 -11.361328125 287.31640625 -11.361328125Q198.232421875 -11.361328125 146.083984375 20.638671875Q93.935546875 52.638671875 71.361328125 112.5322265625Q48.787109375 172.42578125 48.787109375 254.787109375V557.064453125Q48.787109375 640.212890625 71.4677734375 698.8935546875Q94.1484375 757.57421875 146.1904296875 788.861328125Q198.232421875 820.1484375 287.31640625 820.1484375Q377.1875 820.1484375 429.623046875 788.7548828125Q482.05859375 757.361328125 504.7392578125 698.787109375Q527.419921875 640.212890625 527.419921875 557.064453125V254.57421875Q527.419921875 197.1484375 516.6005859375 150.6162109375Q505.78125 104.083984375 481.7490234375 69.9775390625Q457.716796875 35.87109375 417.865234375 16.296875Q430.65234375 2.083984375 444.65234375 -12.0546875Q458.65234375 -26.193359375 472.65234375 -38.2255859375Q486.65234375 -50.2578125 500.2265625 -57.68359375ZM287.31640625 107.548828125Q319.1484375 107.548828125 334.27734375 122.5068359375Q349.40625 137.46484375 354.2578125 161.9130859375Q359.109375 186.361328125 359.109375 214.044921875V596.59375Q359.109375 625.064453125 354.2578125 648.90625Q349.40625 672.748046875 334.27734375 687.4931640625Q319.1484375 702.23828125 287.31640625 702.23828125Q255.697265625 702.23828125 240.85546875 687.4931640625Q226.013671875 672.748046875 221.5556640625 648.90625Q217.09765625 625.064453125 217.09765625 596.59375V214.044921875Q217.09765625 186.361328125 221.5556640625 161.9130859375Q226.013671875 137.46484375 240.85546875 122.5068359375Q255.697265625 107.548828125 287.31640625 107.548828125Z"/>
      <path transform="translate(590 840) scale(1 -1)" d="M149.59375 -9.57421875Q114.806640625 -9.57421875 91.4775390625 8.0322265625Q68.1484375 25.638671875 57.1064453125 55.787109375Q46.064453125 85.935546875 46.064453125 121.806640625V578H197.142578125V143.57421875Q197.142578125 120.4453125 204.9619140625 107.66796875Q212.78125 94.890625 233.697265625 94.890625Q246.1875 94.890625 259.7841796875 101.455078125Q273.380859375 108.01953125 287.4453125 116.72265625V578H437.736328125V0H287.4453125V53.8515625Q257.083984375 25.27734375 222.37109375 7.8515625Q187.658203125 -9.57421875 149.59375 -9.57421875Z"/>
      <path transform="translate(1094 840) scale(1 -1)" d="M151.232421875 -9.57421875Q109.361328125 -9.57421875 80.212890625 11.1064453125Q51.064453125 31.787109375 36.064453125 63.861328125Q21.064453125 95.935546875 21.064453125 129.935546875Q21.064453125 183.935546875 41.8193359375 220.935546875Q62.57421875 257.935546875 96.8291015625 283.0419921875Q131.083984375 308.1484375 172.9775390625 325.9677734375Q214.87109375 343.787109375 256.935546875 358.638671875V413.01953125Q256.935546875 432.27734375 253.72265625 446.2255859375Q250.509765625 460.173828125 242.3388671875 467.73828125Q234.16796875 475.302734375 217.826171875 475.302734375Q202.123046875 475.302734375 193.345703125 468.451171875Q184.568359375 461.599609375 180.9296875 449.396484375Q177.291015625 437.193359375 176.50390625 421.638671875L173.35546875 382.40625L31.1484375 387.98046875Q35.509765625 490.27734375 84.2001953125 538.92578125Q132.890625 587.57421875 231.123046875 587.57421875Q318.697265625 587.57421875 360.6005859375 539.3935546875Q402.50390625 491.212890625 402.50390625 411.658203125V142.935546875Q402.50390625 108.8515625 404.00390625 82.27734375Q405.50390625 55.703125 408.00390625 35.3837890625Q410.50390625 15.064453125 412.50390625 0H276.72265625Q273.72265625 21.509765625 269.6162109375 47.9775390625Q265.509765625 74.4453125 263.509765625 82.638671875Q253.509765625 47.064453125 225.796875 18.7451171875Q198.083984375 -9.57421875 151.232421875 -9.57421875ZM205.826171875 96.59375Q217.103515625 96.59375 226.7744140625 101.658203125Q236.4453125 106.72265625 244.296875 114.6806640625Q252.1484375 122.638671875 256.935546875 129.638671875V288.916015625Q235.87109375 276.490234375 217.806640625 263.6708984375Q199.7421875 250.8515625 186.7841796875 235.7451171875Q173.826171875 220.638671875 166.6875 202.712890625Q159.548828125 184.787109375 159.548828125 162.1484375Q159.548828125 131.87109375 171.76171875 114.232421875Q183.974609375 96.59375 205.826171875 96.59375Z"/>
      <path transform="translate(1557 840) scale(1 -1)" d="M51.638671875 0V578H202.716796875V520.212890625Q234.078125 551.1484375 268.6845703125 569.361328125Q303.291015625 587.57421875 342.142578125 587.57421875Q377.9296875 587.57421875 400.365234375 569.9677734375Q422.80078125 552.361328125 433.8427734375 522.6064453125Q444.884765625 492.8515625 444.884765625 456.193359375V0H294.59375V431.490234375Q294.59375 454.619140625 287.16796875 466.896484375Q279.7421875 479.173828125 258.826171875 479.173828125Q247.123046875 479.173828125 232.345703125 472.609375Q217.568359375 466.044921875 202.716796875 454.98046875V0Z"/>
      <path transform="translate(2064 840) scale(1 -1)" d="M226.890625 -6.42578125Q166.1484375 -6.42578125 132.7451171875 12.1484375Q99.341796875 30.72265625 86.0546875 66.0517578125Q72.767578125 101.380859375 72.767578125 151.251953125V478.6640625H15.703125V578H72.767578125V752.509765625H225.419921875V578H309.76171875V478.6640625H225.419921875V165.3359375Q225.419921875 138.419921875 239.1748046875 126.6748046875Q252.9296875 114.9296875 276.845703125 114.9296875Q288.78125 114.9296875 299.6748046875 116.3232421875Q310.568359375 117.716796875 319.78125 118.716796875V1.1484375Q305.291015625 -1.064453125 279.6328125 -3.7451171875Q253.974609375 -6.42578125 226.890625 -6.42578125Z"/>
      <path transform="translate(2420 840) scale(1 -1)" d="M62.31640625 -163.103515625V-56.703125Q95.01953125 -56.703125 116.0517578125 -52.8095703125Q137.083984375 -48.916015625 147.4775390625 -38.2353515625Q157.87109375 -27.5546875 157.87109375 -8.98046875Q157.87109375 6.31640625 151.658203125 32.2001953125Q145.4453125 58.083984375 136.658203125 89.935546875L4.916015625 578H148.3359375L222.400390625 223.13671875L281.658203125 578H425.865234375L291.80078125 -17.83203125Q279.65234375 -74 252.50390625 -105.583984375Q225.35546875 -137.16796875 185.494140625 -150.1357421875Q145.6328125 -163.103515625 94.20703125 -163.103515625Z"/>
  </g>
  <circle cx="2930" cy="766" r="46" fill="url(#w2-qw-dot)"/>
</svg>
      </div>
      <h1 id="pitch-title">One account.<br>Every <span class="grad">orbit</span> of your work.</h1>
      <p class="lede lede-long">Quanty is your personal AI agent across <strong>QuantMail</strong>, <strong>QuantGit</strong>, <strong>QuantZing</strong> and <strong>QuantCooks</strong>. Sign in once with QuantID and pick up right where you left off — on web, desktop and mobile.</p>
      <p class="lede lede-short">Your personal AI agent across QuantMail, QuantGit, QuantZing and QuantCooks. One QuantID unlocks every app.</p>
      <ul class="features" aria-label="Highlights">
        <li>
          <span class="fic" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 4.5 6v6c0 4.6 3.2 7.7 7.5 9 4.3-1.3 7.5-4.4 7.5-9V6L12 3Z"/><path d="m9 12 2.2 2.2L15.2 10"/></svg></span>
          <b>Single identity</b><span>One QuantID for every Quantrinity app.</span>
        </li>
        <li>
          <span class="fic" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="3.2"/><path d="M5.5 20c.8-3.3 3.3-5.2 6.5-5.2s5.7 1.9 6.5 5.2"/><path d="M17.5 4.5a4 4 0 0 1 0 7"/></svg></span>
          <b>Passkeys first</b><span>Face, fingerprint or security key — no passwords to leak.</span>
        </li>
        <li>
          <span class="fic" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2.8 14.6 9l6.6.5-5 4.3 1.6 6.4L12 16.8 6.2 20.2l1.6-6.4-5-4.3L9.4 9 12 2.8Z"/></svg></span>
          <b>Built for agents</b><span>Memory, tools and goals carry across every session.</span>
        </li>
      </ul>
    </section>

    <section class="auth" aria-labelledby="signin-title">
      <div class="card">
        <div class="eyebrow">
          <span class="k">Sign in</span>
          <span class="secure"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4.5" y="10.5" width="15" height="10" rx="2.5"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/></svg> Protected by QuantID</span>
        </div>
        <h2 id="signin-title">Welcome back to Quanty</h2>
        <p class="sub">Use your QuantID account to continue. No separate Quanty password — one identity powers the whole ecosystem.</p>
        <div class="provider-list">
__PROVIDER_BUTTONS__
        </div>
        <div class="divider"><span>Why QuantID</span></div>
        <ul class="points">
          <li><span class="tick" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12 4.5 4.5L19 7"/></svg></span><span><b>Passkeys &amp; recovery codes</b> — sign in with Face ID, Touch ID or a security key.</span></li>
          <li><span class="tick" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12 4.5 4.5L19 7"/></svg></span><span><b>One session, every app</b> — QuantMail, QuantGit, QuantZing, QuantCooks and Quanty stay in sync.</span></li>
          <li><span class="tick" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12 4.5 4.5L19 7"/></svg></span><span><b>Your data stays yours</b> — QuantID never shares your password with Quanty.</span></li>
        </ul>
        <p class="fine">By signing in you agree to the <a href="https://quantrinity.in/terms">Terms of Service</a> and <a href="https://quantrinity.in/privacy">Privacy Policy</a>. New to Quantrinity? Your QuantID is created automatically on first sign-in.</p>
      </div>
      <div class="trust">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4.5" y="10.5" width="15" height="10" rx="2.5"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/></svg>
        <span>End-to-end encrypted session · OIDC + PKCE · Passkey ready</span>
      </div>
      <div class="help">Trouble signing in? <a href="https://quantrinity.in/help">Get help</a></div>
    </section>
  </div>
  </main>

  <footer class="foot">
    <nav class="ecosystem" aria-label="QuantOS ecosystem">
      <span class="eco-label">QuantOS ecosystem</span>
      <a class="eco eco-mail" href="https://quantmail.in" target="_blank" rel="noopener noreferrer"><span class="dot" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="m4 7.5 8 6 8-6"/></svg></span>QuantMail</a>
      <a class="eco eco-git" href="https://git.quantrinity.in" target="_blank" rel="noopener noreferrer"><span class="dot" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="6.5" cy="6" r="2.2"/><circle cx="6.5" cy="18" r="2.2"/><circle cx="17.5" cy="9" r="2.2"/><path d="M6.5 8.2v7.6"/><path d="M17.5 11.2c0 3.3-4.2 3.3-7.5 3.3"/></svg></span>QuantGit</a>
      <a class="eco eco-zing" href="https://quantzing.quantrinity.in" target="_blank" rel="noopener noreferrer"><span class="dot" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5 14 9l5.5 2-5.5 2-2 5.5-2-5.5L4.5 11 10 9l2-5.5Z"/></svg></span>QuantZing</a>
      <a class="eco eco-cooks" href="https://cooks.quantrinity.in" target="_blank" rel="noopener noreferrer"><span class="dot" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14a7 7 0 0 1-14 0Z"/><path d="M9 8.5c0-1.6 1.3-1.8 1.3-3.2M13.5 8.5c0-1.6 1.3-1.8 1.3-3.2"/></svg></span>QuantCooks</a>
      <a class="eco eco-quanty" href="https://quanty.quantrinity.in" aria-current="page"><span class="dot" aria-hidden="true"><svg viewBox="0 0 512 512"><circle cx="242" cy="234" r="106" fill="none" stroke="#fff" stroke-width="52" stroke-dasharray="380 300" stroke-linecap="round" transform="rotate(70 242 234)"/><path d="M300 300 L384 384" stroke="#fff" stroke-width="52" stroke-linecap="round"/></svg></span>Quanty <span class="active-tag">You're here</span></a>
    </nav>
    <div class="legal">
      <a href="https://quantrinity.in/terms">Terms</a>
      <a href="https://quantrinity.in/privacy">Privacy</a>
      <a href="https://quantrinity.in/help">Help</a>
      <span class="copy">© 2026 Quantrinity</span>
    </div>
  </footer>
__PASSWORD_SCRIPT__
</body>
</html>
"""

_NOTICE_HTML_TEMPLATE = """\
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Mona+Sans:wght@200..900&amp;family=Oswald:wght@200..700&amp;display=swap">
<style>
  :root {
    --background-base: #0b0a1a;
    --midground: #8b6cff;
    --foreground: #ffffff;
    --hairline: color-mix(in srgb, #8b6cff 22%, transparent);
  }
  *, *::before, *::after { box-sizing: border-box; }
  html, body {
    margin: 0; padding: 0; min-height: 100%;
    background: var(--background-base);
    color: var(--foreground);
    font-family: 'Mona Sans', system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    font-size: 16px; line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }
  body {
    display: grid; place-items: center;
    padding: clamp(1.5rem, 6vh, 6rem) 1.25rem;
  }
  main {
    width: 100%; max-width: 32rem;
    padding: 2.25rem 2rem;
    background: color-mix(in srgb, #ffffff 2%, var(--background-base));
    border: 1px solid var(--hairline);
    box-shadow:
      inset 1px 1px 0 0 color-mix(in srgb, #ffffff 5%, transparent),
      inset -1px -1px 0 0 rgba(0, 0, 0, 0.4),
      0 24px 60px -20px rgba(0, 0, 0, 0.6);
  }
  h1 {
    margin: 0 0 1rem;
    font-family: 'Oswald', system-ui, sans-serif;
    font-weight: 600; font-size: 1.5rem;
    letter-spacing: 0.05em; text-transform: uppercase;
    color: var(--midground);
  }
  p { margin: 0 0 1rem; }
  code {
    background: var(--midground);
    color: var(--background-base);
    padding: 0.1em 0.35em;
    font-family: 'Courier New', monospace;
    font-size: 0.9em;
  }
  a { color: var(--midground); }
</style>
</head>
<body>
<main>
<h1>{heading}</h1>
{body}
</main>
</body>
</html>
"""


def _render_notice_html(*, title: str, heading: str, body: str) -> str:
    """Render a notice-only page in the login design system (literal CSS braces, no ``str.format``)."""
    return (
        _NOTICE_HTML_TEMPLATE
        .replace("{title}", title)
        .replace("{heading}", heading)
        .replace("{body}", body)
    )


_EMPTY_HTML = _render_notice_html(
    title="Sign-in unavailable — Quanty",
    heading="Sign-in unavailable",
    body=(
        "<p>This dashboard is bound to a non-loopback host but no authentication\n"
        "providers are available.</p>\n"
        "<p>Configure the bundled username/password provider or an OAuth provider.\n"
        'See the <a href="https://hermes-agent.nousresearch.com/docs/user-guide/features/web-dashboard#authentication-gated-mode">dashboard\n'
        "authentication documentation</a> for setup instructions.</p>\n"
        "<p>For auth-free local use, bind to <code>127.0.0.1</code> and connect through\n"
        "an SSH tunnel or Tailscale.</p>"
    ),
)

# Token-gated deployment (every registered provider is provisioned-credential-only):
# there is nothing to click, so the page explains the credential channel instead of
# rendering an empty options list. {provider_names} / {note} are pre-escaped HTML.
_TOKEN_MODE_HTML = _render_notice_html(
    title="Token-gated dashboard — Quanty",
    heading="Token-gated dashboard",
    body=(
        "<p>This deployment authenticates with a provisioned credential\n"
        "({provider_names}), not a browser sign-in.</p>\n"
        "<p>{note}</p>"
    ),
)

# Loopback gateway-hosted Webapp (``private_launch(app.state)``): browser login cookies on
# 127.0.0.1 are shared across ports (RFC 6265 §8.5), so the loopback Webapp opens strictly
# via a ``hermes webapp`` private launch link rather than browser sign-in cookies.
_PRIVATE_LAUNCH_HTML = _render_notice_html(
    title="Launch-link sign-in — Quanty",
    heading="Open with Quanty",
    body=(
        "<p>This local loopback Webapp opens through a private launch link,\n"
        "not browser sign-in cookies.</p>\n"
        "<p>Run <code>hermes webapp</code> on this computer to open and sign\n"
        "this browser in.</p>\n"
        "<p>To use browser sign-in over the network, bind the Webapp to a\n"
        "non-loopback address or set <code>webapp.public_url</code>.</p>"
    ),
)

# The same rule on the standalone loopback dashboard, whose links come from ``hermes dashboard``.
_PRIVATE_DASHBOARD_LAUNCH_HTML = _render_notice_html(
    title="Launch-link sign-in — Quanty",
    heading="Open with Quanty",
    body=(
        "<p>This local dashboard opens through a one-use launch link,\n"
        "not browser sign-in cookies.</p>\n"
        "<p>Run <code>hermes dashboard</code> in a terminal on this computer\n"
        "for a link that signs this browser in.</p>"
    ),
)


def render_private_launch_html(surface: str = "webapp") -> str:
    """Return the notice-only HTML for ``GET /login`` on a loopback Webapp or dashboard."""
    return _PRIVATE_DASHBOARD_LAUNCH_HTML if surface == "dashboard" else _PRIVATE_LAUNCH_HTML


# A repeat of a native sign-in's completed ``/auth/callback`` (``completed_callbacks``): the browser
# step is done, so the tab points back to the app instead of the provider's invalid_grant error. It
# claims no sign-in: the app has yet to redeem its one-time code at ``/auth/native/token``.
_NATIVE_SIGN_IN_DONE_HTML = _render_notice_html(
    title="Return to the app — Hermes Agent",
    heading="You can return to the app",
    body=(
        "<p>This browser step is already done.</p>\n"
        "<p>You can close this tab and return to the app.</p>"
    ),
)


def render_native_sign_in_done_html() -> str:
    """Return the notice-only HTML for a repeated native sign-in callback."""
    return _NATIVE_SIGN_IN_DONE_HTML


# Emitted ONLY when a ``supports_password`` provider is listed, so OAuth-only
# login pages stay script-free. Plain string (not ``str.format``): braces are
# literal. One delegated submit handler covers every form; the provider name
# comes from the form's ``data-provider`` attribute.
#
# Reverse-proxy prefix support: the script reads ``data-prefix`` from the
# ``<main>`` element (set by :func:`render_login_html`) and prepends it
# to the POST target and the post-login landing path so the login flow
# works behind ``X-Forwarded-Prefix`` proxies.
_PASSWORD_FORM_SCRIPT = """\
<script>
(function () {
  var mainEl = document.querySelector('main');
  var prefix = (mainEl && mainEl.getAttribute('data-prefix')) || '';
  function handle(form) {
    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      var err = form.querySelector('.form-error');
      var btn = form.querySelector('button[type=submit]');
      if (err) { err.hidden = true; err.textContent = ''; }
      if (btn) { btn.disabled = true; }
      var body = {
        provider: form.getAttribute('data-provider') || '',
        username: (form.querySelector('input[name=username]') || {}).value || '',
        password: (form.querySelector('input[name=password]') || {}).value || '',
        next: (form.querySelector('input[name=next]') || {}).value || ''
      };
      fetch(prefix + '/auth/password-login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        credentials: 'same-origin'
      }).then(function (resp) {
        if (resp.ok) {
          return resp.json().then(function (data) {
            window.location.assign((data && data.next) || (prefix + '/'));
          });
        }
        var msg = resp.status === 429
          ? 'Too many attempts. Please wait and try again.'
          : (resp.status === 401 ? 'Invalid username or password.'
                                 : 'Sign-in failed. Please try again.');
        if (err) { err.textContent = msg; err.hidden = false; }
        if (btn) { btn.disabled = false; }
      }).catch(function () {
        if (err) { err.textContent = 'Network error. Please try again.'; err.hidden = false; }
        if (btn) { btn.disabled = false; }
      });
    });
  }
  var forms = document.querySelectorAll('form.provider-form');
  for (var i = 0; i < forms.length; i++) { handle(forms[i]); }
})();
</script>
"""


def render_login_html(*, next_path: str = "", prefix: str = "") -> str:
    """Return the full HTML for ``GET /login``.

    ``next_path`` is threaded into each provider button/form so the OAuth round
    trip carries it end-to-end. The caller validates it same-origin; it is
    HTML-escaped here as defence in depth.

    ``prefix`` — when set, the path prefix from ``X-Forwarded-Prefix``
    (e.g. ``"/hermes"``). Prepended to all auth URLs so the login page
    works behind a reverse proxy that mounts the dashboard at a
    sub-path. Empty string (default) means no prefix — bare-root
    deploys are unaffected.
    """
    providers = list_session_providers()
    if not providers:
        return _EMPTY_HTML
    # URL-encode then HTML-escape, matching the gate's ``_safe_next_target``
    # shape so a round-tripped value is byte-identical.
    next_qs = f"&next={html.escape(quote(next_path, safe=''), quote=True)}" if next_path else ""
    interactive = list_interactive_entries()  # named by registry key, never a re-read of ``p.name``
    if not interactive:
        # A deployment authenticated by a provisioned credential (e.g. the
        # session-token provider): there is nothing to click. Say so instead of
        # rendering a page with no sign-in options.
        names = ", ".join(html.escape(p.display_name) for p in providers)
        # str.replace, not str.format: the template's CSS braces are literal.
        return (_TOKEN_MODE_HTML
                .replace("{provider_names}", names)
                .replace("{note}",
                         "Clients authenticate with the deployment&rsquo;s provisioned "
                         "credential (<code>Authorization: Bearer</code>, or "
                         "<code>?token=</code> on the /api/ws upgrade) &mdash; e.g. Quanty "
                         "Desktop&rsquo;s &ldquo;Session token&rdquo; remote-gateway field. "
                         "There is no browser sign-in flow."))
    buttons = [
        _render_password_form(name, p, next_path, prefix=prefix)
        if getattr(p, "supports_password", False) else
        f'      <a class="provider-btn" '
        f'href="{prefix}/auth/login?provider={html.escape(name, quote=True)}{next_qs}">'
        f'Sign in with {html.escape("Quanty ID" if name == "self-hosted" else p.display_name)}</a>'
        for name, p in interactive
    ]
    needs_password_script = any(getattr(p, "supports_password", False) for _, p in interactive)
    html_out = (
        _LOGIN_HTML_TEMPLATE
        .replace("__PROVIDER_BUTTONS__", "\n".join(buttons))
        .replace("__PASSWORD_SCRIPT__", _PASSWORD_FORM_SCRIPT if needs_password_script else "")
    )
    # Inject the reverse-proxy prefix so the password-login JS can read
    # it from the <main> element's data attribute.  ``str.replace`` after ``str.format``
    # avoids interfering with the CSS ``{{ }}`` doubling in the template.
    return _apply_proxy_prefix(html_out, prefix)


def _apply_proxy_prefix(html_out: str, prefix: str) -> str:
    """Rewrite a rendered login-family page for a reverse-proxy sub-path.

    A no-op when *prefix* is empty (bare-root deploys are byte-for-byte
    unaffected): ``<main>`` gains ``data-prefix`` so the password-login JS (a
    plain string, never ``str.format``-aware) can prepend the prefix to its
    fetch target and post-login landing. The fonts are absolute Google Fonts
    URLs and need no rewrite.
    """
    if not prefix:
        return html_out
    return html_out.replace("<main>", f'<main data-prefix="{prefix}">', 1)


def render_native_provider_choice_html(
        *, providers, authorize_path: str, code_challenge: str,
        code_challenge_method: str, redirect_uri: str, state: str,
        prefix: str = "") -> str:
    """Provider picker for a native authorize request with more than one interactive provider.

    Every link re-enters ``/auth/native/authorize`` with the SAME desktop PKCE inputs plus an
    explicit ``provider`` (``providers`` are ``(registry key, provider)`` entries from
    :func:`~hermes_cli.dashboard_auth.registry.list_interactive_entries`), so the choice never leaves
    the validated native flow. ``prefix``
    (from ``X-Forwarded-Prefix``) marks the page so it works behind
    a reverse-proxy sub-path; the buttons' ``authorize_path`` is already prefixed by the caller.
    """
    common = {"code_challenge": code_challenge, "code_challenge_method": code_challenge_method,
              "redirect_uri": redirect_uri, "state": state}
    buttons = []
    for name, p in providers:
        href = html.escape(f"{authorize_path}?{urlencode({**common, 'provider': name})}",
                           quote=True)
        buttons.append(f'      <a class="provider-btn" href="{href}">'
                       f'Sign in with {html.escape("Quanty ID" if name == "self-hosted" else p.display_name)}</a>')
    if not buttons:
        return _EMPTY_HTML
    return _apply_proxy_prefix(
        _LOGIN_HTML_TEMPLATE
        .replace("__PROVIDER_BUTTONS__", "\n".join(buttons))
        .replace("__PASSWORD_SCRIPT__", ""),
        prefix)


def _render_password_form(name: str, provider, next_path: str, *, prefix: str = "") -> str:
    """Username/password form for a ``supports_password`` provider.

    ``next_path`` rides in a hidden field (already validated by the caller,
    HTML-escaped here). The provider's registry key *name* is a ``data-``
    attribute so the script does not depend on field ordering.

    ``prefix`` — reverse-proxy path prefix (e.g. ``"/hermes"``); kept for
    interface parity with the other renderers (the submit handler reads
    the prefix from ``<main data-prefix>``).
    """
    pname = html.escape(name, quote=True)
    plabel = html.escape(provider.display_name)
    safe_next = html.escape(next_path, quote=True) if next_path else ""
    return (
        f'      <form class="provider-form" data-provider="{pname}" '
        f'autocomplete="on">\n'
        f'        <div class="form-title">Sign in with {plabel}</div>\n'
        f'        <input type="hidden" name="next" value="{safe_next}">\n'
        f'        <label class="field">\n'
        f'          <span class="field-label">Username</span>\n'
        f'          <input class="field-input" type="text" name="username" '
        f'autocomplete="username" autocapitalize="none" '
        f'autocorrect="off" spellcheck="false" required>\n'
        f'        </label>\n'
        f'        <label class="field">\n'
        f'          <span class="field-label">Password</span>\n'
        f'          <input class="field-input" type="password" name="password" '
        f'autocomplete="current-password" required>\n'
        f'        </label>\n'
        f'        <div class="form-error" role="alert" hidden></div>\n'
        f'        <button class="provider-btn" type="submit">Sign in</button>\n'
        f'      </form>'
    )
