/* Kairos Bar website — language switch (EN/PT), mobile menu, reveal on scroll, dock clock. */
(function () {
  "use strict";

  var STORAGE_KEY = "kairos-bar-lang";
  var SUPPORTED = ["en", "pt"];

  /* Portuguese strings. English is the source text in index.html. */
  var PT = {
    "skip": "Saltar para o conteúdo",
    "nav.features": "Funcionalidades",
    "nav.editions": "Edições",
    "nav.platforms": "Plataformas",
    "nav.faq": "FAQ",
    "lang.label": "Idioma",
    "gh.label": "Kairos Bar no GitHub",
    "menu.label": "Menu",

    "hero.eyebrow": "Dock de produtividade e companheiro interativo",
    "hero.title": "Dê espaço ao que importa.",
    "hero.sub": "O seu ambiente de trabalho, bem organizado. Conheça o Kairos Bar — uma dock de produtividade com um companheiro interativo, pensada para tornar o dia a dia no computador mais intencional.",
    "hero.cta": "Transferir o Kairos Bar",
    "hero.gh": "Explorar no GitHub",
    "hero.m1": "Linux e Windows",
    "hero.m2": "GPL-3.0-or-later",
    "hero.m3": "Linux 1.7.0 beta 4",
    "hero.caption": "Ilustração da barra e do Kai. Não é uma captura de ecrã.",

    "rail.label": "Módulos",
    "rail.search": "Pesquisa",
    "rail.clipboard": "Clipboard",
    "rail.media": "Multimédia",
    "rail.color": "Seletor de cor",
    "rail.timer": "Temporizador",
    "rail.reminders": "Lembretes",
    "rail.notes": "Notas",
    "rail.tools": "Ferramentas",
    "rail.flow": "Flow",

    "features.eyebrow": "Funcionalidades",
    "features.title": "Tudo à mão, nada pelo caminho.",
    "features.sub": "Uma barra GTK 4 que fica na margem do ecrã e reúne num só sítio as pequenas ferramentas de um dia de trabalho.",

    "f.dock.t": "Dock de produtividade",
    "f.dock.d": "Uma barra que reserva apenas o espaço de que precisa. Escolha a posição, a altura, o tamanho dos ícones e o comprimento, defina a cor e a opacidade do fundo e, se quiser, integre-a no GNOME com o Blur my Shell.",
    "f.kai.t": "Kai — companheiro interativo",
    "f.kai.d": "Um pequeno companheiro com expressões e estados de espírito. Faça festas ao Kai, arraste-o pela zona livre da barra ou largue ficheiros sobre ele para os converter.",
    "f.qa.t": "Ações rápidas e utilitários",
    "f.qa.d": "Ferramentas do dia a dia a um clique.",
    "f.qa.c1": "Pesquisa de apps e ficheiros",
    "f.qa.c2": "Histórico da área de transferência",
    "f.qa.c3": "Seletor de cor",
    "f.qa.c4": "Temporizador e Pomodoro",
    "f.qa.c5": "Lembretes",
    "f.qa.c6": "Notas",
    "f.qa.c7": "Calculadora",
    "f.qa.c8": "Conversão de ficheiros",
    "f.media.t": "Controlos multimédia",
    "f.media.d": "Controle o leitor que já está a tocar — anterior, reproduzir e pausar, seguinte — com a capa do álbum, através da interface padrão MPRIS.",
    "f.flow.t": "Kairos Flow — Perfis",
    "f.flow.d": "Mude os módulos da barra conforme aquilo que está a fazer. Aplique um perfil manualmente ou ative sugestões opcionais com base na janela ativa (X11).",
    "f.cust.t": "Personalização e preferências",
    "f.cust.d": "As definições aplicam-se em tempo real e mantêm-se entre sessões. Os dados e a configuração seguem as pastas XDG padrão, sem nada escondido em locais estranhos.",
    "f.syn.t": "Synapse — conversa com IA local",
    "badge.kbs": "Só no KBS",
    "f.syn.d": "Converse com o Kai através de uma camada de conversação alimentada por um modelo de linguagem executado localmente no seu computador. Disponível na edição KBS para Linux e Windows.",
    "f.syn.n": "O Synapse está disponível no KBS para Linux e Windows. O projeto KBS para Windows é uma build Alpha separada e ainda não está incluído no ZIP KB atualmente publicado.",

    "ed.eyebrow": "Edições",
    "ed.title": "Duas edições. Uma diferença.",
    "ed.sub": "O Synapse é a única coisa que as separa. Tudo o resto é comum.",
    "ed.kb.t": "Kairos Bar Standard",
    "ed.kb.d": "A experiência principal: a dock de produtividade e o Kai.",
    "ed.kb.l1": "Dock de produtividade",
    "ed.kb.l2": "Companheiro Kai",
    "ed.kb.l3": "Módulos e ferramentas",
    "ed.kb.l4": "Sem Synapse",
    "ed.kbs.t": "Kairos Bar Synapse",
    "ed.kbs.d": "Tudo o que existe no KB, mais uma camada de conversação.",
    "ed.kbs.l1": "Tudo o que existe no KB",
    "ed.kbs.l2": "Conversação Synapse",
    "ed.kbs.l3": "Modelo de linguagem local",
    "ed.kbs.l4": "Requer recursos adicionais e configuração",

    "pl.eyebrow": "Plataformas",
    "pl.title": "Linux estável. Windows em Alpha.",
    "pl.sub": "Preferimos dizer-lhe com exatidão em que ponto estamos, em vez de prometer mais do que foi testado.",
    "pl.linux.badge": "Plataforma principal",
    "pl.linux.d": "As versões são publicadas como pacotes DEB para Ubuntu Noble (24.04) e derivadas compatíveis.",
    "pl.linux.n": "A dock depende de funcionalidades do gestor de janelas que variam entre ambientes de trabalho. Foi pensada para sessões X11; em Wayland o comportamento depende do compositor, e o GNOME em Wayland recorre ao XWayland quando está disponível. A validação ainda está em curso, por isso o suporte entre distribuições não está garantido.",
    "pl.linux.link": "Ler as notas de compatibilidade",
    "pl.win.badge": "Alpha",
    "pl.win.d": "As duas edições para Windows estão disponíveis em Alpha: KB (Standard) e KBS (Synapse), que inclui conversação com IA local. O projeto KBS para Windows é uma build separada; o seu ZIP ainda não foi publicado. A validação nativa no Windows 11 continua pendente.",
    "pl.win.n": "A validação ainda é limitada; conte com arestas por limar e trate-a como uma pré-visualização para testes e feedback.",

    "dl.eyebrow": "Transferências",
    "dl.title": "Obtenha o Kairos Bar",
    "dl.sub": "As transferências estão no GitHub Releases. Escolha a versão para o seu sistema.",
    "dl.linux.v": "Versão",
    "dl.linux.d": "DEB para Ubuntu Noble",
    "dl.linux.cta": "Transferir para Linux",
    "dl.win.d": "ZIP KB disponível · pacote KBS Windows Alpha pendente",
    "dl.win.cta": "Transferir KB para Windows",
    "dl.all": "Ver todas as versões",

    "faq.eyebrow": "FAQ",
    "faq.title": "Perguntas, respondidas.",
    "faq.q1": "O que é o Kairos Bar?",
    "faq.a1": "O Kairos Bar é uma dock de produtividade para o ambiente de trabalho com um companheiro interativo chamado Kai. Reúne numa só barra controlos multimédia, histórico da área de transferência, temporizador, notas, pesquisa e outras pequenas ferramentas, e adapta-se à sua forma de trabalhar.",
    "faq.q2": "Qual é a diferença entre KB e KBS?",
    "faq.a2": "O KB (Standard) é a experiência principal: a dock, o Kai e as ferramentas. O KBS (Synapse) inclui tudo isso e acrescenta o Synapse, uma camada de conversação alimentada por um modelo de linguagem executado localmente. O KBS requer recursos adicionais e configuração.",
    "faq.q3": "O Synapse funciona localmente?",
    "faq.a3": "Sim. O Synapse assenta num modelo de linguagem executado no seu próprio computador. Faz parte apenas da edição KBS.",
    "faq.q4": "Que sistemas operativos são suportados?",
    "faq.a4": "O Linux é a plataforma principal, com versões DEB para Ubuntu Noble. As edições KB (Standard) e KBS (Synapse) têm implementações Alpha para Windows. O projeto KBS para Windows é separado e o seu ZIP ainda não está anexado ao release público; a transferência Windows atualmente disponível contém apenas o KB. A compatibilidade nativa com Windows ainda está a ser validada.",
    "faq.q5": "O Kairos Bar é de código aberto?",
    "faq.a5": "Sim. É distribuído sob a Licença Pública Geral GNU, versão 3 ou posterior (GPL-3.0-or-later), e o código-fonte está no GitHub.",
    "faq.q6": "Como posso reportar um erro?",
    "faq.a6": "Abra uma issue no GitHub e indique o sistema operativo, o ambiente de trabalho, o tipo de sessão (X11 ou Wayland) e a versão do Kairos Bar.",
    "faq.a6l": "Abrir as Issues no GitHub",

    "ft.releases": "Versões",
    "ft.issues": "Issues",
    "ft.license": "Licença",

    "meta.title": "Kairos Bar — Dock de produtividade e companheiro interativo",
    "meta.desc": "O Kairos Bar é uma dock de produtividade gratuita e de código aberto, com um companheiro interativo chamado Kai. As edições KB e KBS estão disponíveis para Linux e Windows; as versões Windows estão em Alpha."
  };

  var EN_META = {
    title: document.title,
    desc: (document.querySelector('meta[name="description"]') || {}).content || ""
  };

  var root = document.documentElement;

  function safeGet() {
    try { return window.localStorage.getItem(STORAGE_KEY); } catch (e) { return null; }
  }
  function safeSet(value) {
    try { window.localStorage.setItem(STORAGE_KEY, value); } catch (e) { /* storage unavailable */ }
  }

  function initialLang() {
    var fromUrl = null;
    try { fromUrl = new URLSearchParams(window.location.search).get("lang"); } catch (e) { /* ignore */ }
    if (fromUrl && SUPPORTED.indexOf(fromUrl) !== -1) return fromUrl;
    var stored = safeGet();
    if (stored && SUPPORTED.indexOf(stored) !== -1) return stored;
    return "en"; // English-first
  }

  function setMeta(selector, attr, value) {
    var el = document.querySelector(selector);
    if (el) el.setAttribute(attr, value);
  }

  function applyLang(lang, persist) {
    var isPt = lang === "pt";

    document.querySelectorAll("[data-i18n]").forEach(function (el) {
      if (el.dataset.en === undefined) el.dataset.en = el.textContent;
      var key = el.getAttribute("data-i18n");
      el.textContent = isPt && PT[key] !== undefined ? PT[key] : el.dataset.en;
    });

    document.querySelectorAll("[data-i18n-aria]").forEach(function (el) {
      if (el.dataset.enAria === undefined) el.dataset.enAria = el.getAttribute("aria-label") || "";
      var key = el.getAttribute("data-i18n-aria");
      el.setAttribute("aria-label", isPt && PT[key] !== undefined ? PT[key] : el.dataset.enAria);
    });

    root.setAttribute("lang", isPt ? "pt" : "en");
    root.setAttribute("data-lang", lang);

    var title = isPt ? PT["meta.title"] : EN_META.title;
    var desc = isPt ? PT["meta.desc"] : EN_META.desc;
    document.title = title;
    setMeta('meta[name="description"]', "content", desc);
    setMeta('meta[property="og:title"]', "content", isPt ? "Kairos Bar — Dê espaço ao que importa." : "Kairos Bar — Make room for what matters.");
    setMeta('meta[name="twitter:title"]', "content", isPt ? "Kairos Bar — Dê espaço ao que importa." : "Kairos Bar — Make room for what matters.");
    setMeta('meta[property="og:description"]', "content", isPt
      ? "Uma dock de produtividade gratuita e de código aberto, com um companheiro interativo. Linux e Windows suportam as edições KB (Standard) e KBS (Synapse); as versões Windows estão em Alpha."
      : "A free, open-source productivity dock with an interactive companion. Linux and Windows support KB (Standard) and KBS (Synapse); Windows builds are Alpha.");
    setMeta('meta[name="twitter:description"]', "content", isPt
      ? "Uma dock de produtividade gratuita e de código aberto, com um companheiro interativo. Linux e Windows suportam as edições KB (Standard) e KBS (Synapse); as versões Windows estão em Alpha."
      : "A free, open-source productivity dock with an interactive companion. Linux and Windows support KB (Standard) and KBS (Synapse); Windows builds are Alpha.");
    setMeta('meta[property="og:locale"]', "content", isPt ? "pt_PT" : "en_US");

    document.querySelectorAll("[data-set-lang]").forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(btn.getAttribute("data-set-lang") === lang));
    });

    if (persist) safeSet(lang);
  }

  /* Language buttons */
  document.querySelectorAll("[data-set-lang]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      applyLang(btn.getAttribute("data-set-lang"), true);
    });
  });

  applyLang(initialLang(), false);

  /* Mobile menu */
  var menuBtn = document.getElementById("menu-btn");
  var nav = document.getElementById("nav");

  function setMenu(open) {
    if (!menuBtn || !nav) return;
    nav.classList.toggle("open", open);
    menuBtn.setAttribute("aria-expanded", String(open));
  }

  if (menuBtn && nav) {
    menuBtn.addEventListener("click", function () {
      setMenu(menuBtn.getAttribute("aria-expanded") !== "true");
    });
    nav.querySelectorAll("a").forEach(function (a) {
      a.addEventListener("click", function () { setMenu(false); });
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") setMenu(false);
    });
    window.addEventListener("resize", function () {
      if (window.innerWidth > 760) setMenu(false);
    });
  }

  /* Reveal on scroll */
  var revealEls = document.querySelectorAll(".reveal");
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  if (reduceMotion || !("IntersectionObserver" in window)) {
    revealEls.forEach(function (el) { el.classList.add("in"); });
  } else {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add("in");
          io.unobserve(entry.target);
        }
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
    revealEls.forEach(function (el) { io.observe(el); });
  }

  /* Live clock in the illustrated docks */
  var clocks = document.querySelectorAll(".dock-clock");
  function tick() {
    if (!clocks.length) return;
    var d = new Date();
    var date = new Intl.DateTimeFormat("pt-AO", { weekday: "short", day: "2-digit", month: "short" }).format(d);
    var time = new Intl.DateTimeFormat("pt-AO", { hour: "2-digit", minute: "2-digit", hour12: false }).format(d);
    clocks.forEach(function (el) { el.textContent = date + " · " + time; });
  }
  tick();
  window.setInterval(tick, 1000);
})();
