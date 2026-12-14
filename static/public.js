const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, character => ({
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;"
}[character]));

function badgeMarkup(team, badges) {
  const initials = String(team).trim().split(/\s+/).slice(0, 2).map(part => part[0] || "").join("").toUpperCase();
  const url = badges?.[team];
  return `<span class="team-badge" aria-hidden="true">${url
    ? `<img src="${escapeHTML(url)}" alt="" onerror="this.style.display='none'">`
    : `<span>${escapeHTML(initials || "FC")}</span>`}</span>`;
}

function matchMarkup(match, title, badges, featured = false) {
  if (!match) return "";
  const winner = match.played
    ? (match.home_score > match.away_score ? match.home
      : match.away_score > match.home_score ? match.away : match.penalty_winner)
    : null;
  const status = match.played ? "Full time" : "Upcoming";
  const homeScore = match.played ? match.home_score : "-";
  const awayScore = match.played ? match.away_score : "-";
  const penalty = match.played && match.home_score === match.away_score
    ? `<p class="penalty-note">Decided on penalties: ${escapeHTML(winner || "Pending")}</p>`
    : "";
  return `<article class="fixture-card ${featured ? "fixture-featured" : ""}">
    <header class="fixture-head"><span>${escapeHTML(title)}</span><span class="match-status ${match.played ? "is-played" : ""}">${status}</span></header>
    <div class="fixture-side ${winner === match.home ? "is-winner" : ""}">${badgeMarkup(match.home, badges)}<span class="fixture-team-name">${escapeHTML(match.home)}</span><strong class="fixture-score">${homeScore}</strong></div>
    <div class="fixture-side ${winner === match.away ? "is-winner" : ""}">${badgeMarkup(match.away, badges)}<span class="fixture-team-name">${escapeHTML(match.away)}</span><strong class="fixture-score">${awayScore}</strong></div>
    ${penalty}
  </article>`;
}

function renderTournament(state) {
  const hasTeams = Array.isArray(state.teams) && state.teams.length > 0;
  const badges = state.team_badges || {};
  const teamHost = document.getElementById("teams");
  const roundsHost = document.getElementById("rounds");
  const tournamentStrip = document.getElementById("tournament-strip");
  const teamsSection = document.getElementById("teams-section");
  const fixturesSection = document.getElementById("fixtures");
  const updateLine = document.getElementById("update-line");
  const heroLink = document.getElementById("hero-link");
  const heroEyebrow = document.getElementById("hero-eyebrow");

  document.body.classList.toggle("fresh-public", !hasTeams);
  tournamentStrip.classList.toggle("hidden", !hasTeams);
  teamsSection.classList.toggle("hidden", !hasTeams);
  fixturesSection.classList.toggle("hidden", !state.draw_done);
  updateLine.classList.toggle("hidden", !hasTeams);
  document.getElementById("hero-index").classList.toggle("hidden", !hasTeams);
  heroLink.classList.toggle("hidden", !hasTeams);

  if (!hasTeams) {
    heroEyebrow.innerHTML = '<span class="live-pulse"></span> TOURNAMENT COMING SOON';
    document.getElementById("hero-deck").textContent = "The stage is set. The competition begins soon.";
    document.getElementById("hero-status").textContent = "Tournament coming soon";
    teamHost.replaceChildren();
    roundsHost.replaceChildren();
    document.getElementById("placement-wrap").classList.add("hidden");
    document.getElementById("standings-section").classList.add("hidden");
    return;
  }

  const totalMatches = (state.rounds || []).reduce((total, round) => total + (round.matches || []).length, 0)
    + Number(Boolean(state.final)) + Number(Boolean(state.third));
  const playedMatches = (state.rounds || []).flatMap(round => round.matches || []).filter(match => match.played).length
    + Number(Boolean(state.final?.played)) + Number(Boolean(state.third?.played));

  document.getElementById("team-count").textContent = state.teams.length;
  document.getElementById("matches-played").textContent = `${playedMatches} / ${totalMatches}`;

  let stage = "Awaiting draw";
  if (state.next_matches_generated) stage = "Final stage";
  else if (state.rounds?.length) stage = state.rounds[state.current_round]?.name || "Tournament complete";
  document.getElementById("stage-name").textContent = stage;
  document.getElementById("match-progress").classList.toggle("hidden", !state.draw_done);
  document.getElementById("hero-status").textContent = state.draw_done ? stage : "Teams registered · Draw pending";
  document.getElementById("hero-deck").textContent = state.draw_done
    ? "The road to the final. Every fixture, every result, one champion."
    : "The teams are in. The draw is next.";
  heroEyebrow.innerHTML = `<span class="live-pulse"></span> ${state.draw_done ? "THE LIVE TOURNAMENT" : "TEAMS REGISTERED"}`;
  document.getElementById("hero-live-tag").textContent = state.draw_done ? "LIVE" : "REGISTERED";
  heroLink.href = state.draw_done ? "#fixtures" : "#teams";
  heroLink.firstChild.textContent = state.draw_done ? "Explore fixtures " : "Meet the teams ";

  teamHost.innerHTML = state.teams.map((team, index) => `<div class="team-tile" style="--tile-order:${index}">${badgeMarkup(team, badges)}<span class="team-tile-name">${escapeHTML(team)}</span><span class="team-number">${String(index + 1).padStart(2, "0")}</span></div>`).join("");

  if (!state.draw_done) {
    roundsHost.innerHTML = `<div class="empty-state"><span class="empty-mark">01</span><div><h3>Draw not yet announced</h3><p>Fixtures will appear here as soon as the draw is complete.</p></div></div>`;
  } else if (state.rounds?.length) {
    roundsHost.innerHTML = state.rounds.map((round, roundIndex) => {
      const byes = round.byes || [];
      const matches = round.matches || [];
      return `<section class="round-block" style="--round-order:${roundIndex}">
        <div class="round-heading"><div><p class="eyebrow">ROUND ${String(roundIndex + 1).padStart(2, "0")}</p><h3>${escapeHTML(round.name)}</h3></div><span class="round-state ${round.completed ? "is-complete" : ""}">${round.completed ? "Complete" : "In progress"}</span></div>
        ${byes.length ? `<p class="bye-note"><span>BYE</span> ${byes.map(escapeHTML).join(" · ")} advance automatically</p>` : ""}
        <div class="fixture-grid">${matches.map((match, matchIndex) => matchMarkup(match, `Match ${String(matchIndex + 1).padStart(2, "0")}`, badges)).join("")}</div>
      </section>`;
    }).join("");
  } else {
    roundsHost.innerHTML = `<div class="empty-state"><span class="empty-mark">02</span><div><h3>Final fixtures are ready</h3><p>The tournament has advanced directly to its final stage.</p></div></div>`;
  }

  const placement = document.getElementById("placement-wrap");
  if (state.next_matches_generated && state.final) {
    placement.classList.remove("hidden");
    document.getElementById("final").innerHTML = matchMarkup(state.final, "Grand final", badges, true);
    document.getElementById("third").innerHTML = state.third
      ? matchMarkup(state.third, "Third-place match", badges)
      : `<div class="empty-state"><div><h3>No third-place fixture</h3><p>This format advances directly to the final.</p></div></div>`;
  } else {
    placement.classList.add("hidden");
  }

  const standingsSection = document.getElementById("standings-section");
  const standingsHost = document.getElementById("standings");
  if (state.rankings?.length) {
    standingsSection.classList.remove("hidden");
    standingsHost.innerHTML = state.rankings.map((standing, index) => `<div class="standing-row standing-${index + 1}">
      <span class="standing-place">${escapeHTML(standing.position)}</span>${badgeMarkup(standing.team, badges)}
      <strong>${escapeHTML(standing.team)}</strong><span class="standing-label">${escapeHTML(standing.label)}</span>
    </div>`).join("");
  } else {
    standingsSection.classList.add("hidden");
    standingsHost.innerHTML = "";
  }
}

let refreshInProgress = false;
let splashStartedAt = Date.now();
let splashHasFailed = false;
let hasLoadedPublicState = false;
const splash = document.getElementById("tournament-splash");
const splashStatus = document.getElementById("splash-status-text");
const splashRetry = document.getElementById("splash-retry");
const splashContinue = document.getElementById("splash-continue");
const offlineBanner = document.getElementById("offline-banner");
const installPrompt = document.getElementById("install-prompt");
const installButton = document.getElementById("install-app");
const installDismiss = document.getElementById("dismiss-install");
const iosInstallHelp = document.getElementById("ios-install-help");
const updateBanner = document.getElementById("update-banner");
const heroPhotos = [...document.querySelectorAll(".hero-photo")];
const hero = document.querySelector(".hero");
const heroSlides = document.querySelector(".hero-slides");
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const splashMessages = ["PREPARING THE ARENA", "LOADING TOURNAMENT", "GETTING MATCHES READY"];
let splashMessageIndex = 0;
let deferredInstallPrompt = null;
let serviceWorkerRegistration = null;
let activeHeroPhoto = 0;
let updateReloading = false;

function setOfflineState(offline) {
  if (offlineBanner) offlineBanner.classList.toggle("hidden", !offline);
  const connection = document.getElementById("connection-state");
  if (connection) connection.textContent = offline ? "Offline snapshot" : "Live updates on";
}

function advanceHeroPhoto() {
  if (document.visibilityState !== "visible" || heroPhotos.length < 2) return;
  heroPhotos[activeHeroPhoto].classList.remove("is-active");
  activeHeroPhoto = (activeHeroPhoto + 1) % heroPhotos.length;
  heroPhotos[activeHeroPhoto].classList.add("is-active");
}

if (heroPhotos.length) heroPhotos[0].classList.add("is-active");
if (!reducedMotion && heroPhotos.length > 1) window.setInterval(advanceHeroPhoto, 9000);

if (hero && heroSlides && !reducedMotion && window.matchMedia("(hover: hover) and (pointer: fine)").matches) {
  let parallaxFrame = 0;
  let pointerX = 0;
  let pointerY = 0;
  hero.addEventListener("pointermove", event => {
    const bounds = hero.getBoundingClientRect();
    pointerX = ((event.clientX - bounds.left) / bounds.width - 0.5) * -7;
    pointerY = ((event.clientY - bounds.top) / bounds.height - 0.5) * -4;
    if (parallaxFrame) return;
    parallaxFrame = window.requestAnimationFrame(() => {
      heroSlides.style.transform = `translate3d(${pointerX}px, ${pointerY}px, 0)`;
      parallaxFrame = 0;
    });
  });
  hero.addEventListener("pointerleave", () => {
    heroSlides.style.transform = "translate3d(0, 0, 0)";
  });
}

function isAppInstalled() {
  return window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
}

function installWasDismissed() {
  try { return window.localStorage.getItem("ktm-install-dismissed") === "1"; }
  catch (_error) { return false; }
}

function showInstallPrompt() {
  if (!installPrompt || isAppInstalled() || installWasDismissed()) return;
  const isIOS = /iphone|ipad|ipod/i.test(window.navigator.userAgent) && !window.MSStream;
  if (!deferredInstallPrompt && !isIOS) return;
  installPrompt.classList.remove("hidden");
  document.body.classList.add("install-visible");
  if (iosInstallHelp) iosInstallHelp.classList.toggle("hidden", !isIOS);
  if (installButton) installButton.textContent = isIOS ? "How to install" : "Install app";
}

function dismissInstallPrompt() {
  if (installPrompt) installPrompt.classList.add("hidden");
  document.body.classList.remove("install-visible");
  try { window.localStorage.setItem("ktm-install-dismissed", "1"); }
  catch (_error) { return; }
}

window.addEventListener("beforeinstallprompt", event => {
  event.preventDefault();
  deferredInstallPrompt = event;
  showInstallPrompt();
});

window.addEventListener("appinstalled", () => {
  deferredInstallPrompt = null;
  if (installPrompt) installPrompt.classList.add("hidden");
  document.body.classList.remove("install-visible");
});

if (installButton) installButton.addEventListener("click", async () => {
  if (!deferredInstallPrompt) {
    if (iosInstallHelp) iosInstallHelp.classList.remove("hidden");
    return;
  }
  deferredInstallPrompt.prompt();
  await deferredInstallPrompt.userChoice;
  deferredInstallPrompt = null;
  if (installPrompt) installPrompt.classList.add("hidden");
  document.body.classList.remove("install-visible");
});

if (installDismiss) installDismiss.addEventListener("click", dismissInstallPrompt);

function showAppUpdate() {
  if (updateBanner) updateBanner.classList.remove("hidden");
}

function registerPublicServiceWorker() {
  if (!("serviceWorker" in navigator)) return;
  navigator.serviceWorker.register("/service-worker.js", { scope: "/" }).then(registration => {
    serviceWorkerRegistration = registration;
    if (registration.waiting && navigator.serviceWorker.controller) showAppUpdate();
    registration.addEventListener("updatefound", () => {
      const installing = registration.installing;
      if (!installing) return;
      installing.addEventListener("statechange", () => {
        if (installing.state === "installed" && navigator.serviceWorker.controller) showAppUpdate();
      });
    });
  }).catch(() => {});

  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (updateReloading) return;
    updateReloading = true;
    window.location.reload();
  });
}

registerPublicServiceWorker();

const applyUpdateButton = document.getElementById("apply-update");
const dismissUpdateButton = document.getElementById("dismiss-update");
if (applyUpdateButton) applyUpdateButton.addEventListener("click", () => {
  if (serviceWorkerRegistration?.waiting) {
    serviceWorkerRegistration.waiting.postMessage({ type: "SKIP_WAITING" });
  } else {
    window.location.reload();
  }
});
if (dismissUpdateButton) dismissUpdateButton.addEventListener("click", () => updateBanner.classList.add("hidden"));

function hideSplash() {
  if (!splash) return;
  const delay = Math.max(0, 500 - (Date.now() - splashStartedAt));
  window.setTimeout(() => splash.classList.add("is-hidden"), delay);
}

function showSplashError() {
  if (!splash) return;
  splashHasFailed = true;
  splash.classList.remove("is-hidden");
  if (splashStatus) splashStatus.textContent = "TOURNAMENT INFORMATION IS UNAVAILABLE";
  if (splashRetry) splashRetry.classList.remove("hidden");
  if (splashContinue) splashContinue.classList.remove("hidden");
}

if (splashRetry) splashRetry.addEventListener("click", () => {
  splashHasFailed = false;
  splashRetry.classList.add("hidden");
  if (splashStatus) splashStatus.textContent = "PREPARING THE ARENA";
  splashStartedAt = Date.now();
  refreshTournament();
});

if (splashContinue) splashContinue.addEventListener("click", () => {
  if (splash) splash.classList.add("is-hidden");
});

async function refreshTournament() {
  if (refreshInProgress) return;
  refreshInProgress = true;
  try {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 8000);
    const response = await fetch("/api/state", { cache: "no-store", signal: controller.signal });
    window.clearTimeout(timeout);
    if (!response.ok) throw new Error("Tournament feed unavailable");
    const state = await response.json();
    renderTournament(state);
    hasLoadedPublicState = true;
    const offline = response.headers.get("X-KTM-Offline") === "1" || !navigator.onLine;
    setOfflineState(offline);
    hideSplash();
    if (splashRetry) splashRetry.classList.add("hidden");
    if (splashContinue) splashContinue.classList.add("hidden");
    showInstallPrompt();
    document.getElementById("updated").textContent = offline
      ? "Showing the last saved tournament snapshot. It may be out of date."
      : `Updated ${new Date().toLocaleTimeString()}`;
  } catch (_error) {
    if (!hasLoadedPublicState) showSplashError();
    else setOfflineState(true);
    const updated = document.getElementById("updated");
    if (updated) updated.textContent = hasLoadedPublicState
      ? "Connection lost. Showing the last loaded data while reconnecting."
      : "Live scores are temporarily unavailable. Use retry or wait for automatic reconnection.";
  } finally {
    refreshInProgress = false;
  }
}

refreshTournament();
window.setInterval(refreshTournament, 3000);
window.setInterval(() => {
  if (splashHasFailed || !splashStatus || !splash || splash.classList.contains("is-hidden")) return;
  splashMessageIndex = (splashMessageIndex + 1) % splashMessages.length;
  splashStatus.textContent = splashMessages[splashMessageIndex];
}, 1200);
window.addEventListener("online", refreshTournament);
window.addEventListener("offline", () => setOfflineState(true));