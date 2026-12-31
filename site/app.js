/* The page has four views: welcome, call, group and result.
   During a call the server sends what was said and what to draw, over /watch. */

const $ = (id) => document.getElementById(id);
const quilt = new Quilt($("quilt"));
const page = {
  call: null, device: null, socket: null, // the browser call
  attempt: null, live: false,             // which try this is, and whether we're through
  now: null, next: null,                  // what's drawn, and what's about to be
  lanes: null,                            // for a group: what's happening with each person
  example: null,
};

const the = (things) => things.map((t) => "the " + t);
function and(words) {
  return words.length < 2 ? words.join("") : words.slice(0, -1).join(", ") + " and " + words.at(-1);
}
function make(tag, text = "", name = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  if (name) element.className = name;
  return element;
}
function view(name) {
  $("stage").dataset.view = name;
}

// ---------------------------------------------------------------- drawing one moment

function draw(now) {
  page.now = now;
  const [people, things] = [now.people.length, now.things.length];
  if (!things) return;
  quilt.show(people, things, now.patches, now.place);
  const all = (people ** things).toLocaleString("en");
  $("count").textContent = now.split ? `Out of ${all} ways, this one is proven fair.`
    : `${all} ways to split ${things} things between ${people} people.` +
      (now.patches ? ` ${now.possible.toLocaleString("en")} could still be fair.` : "");
  $("quilt").setAttribute("aria-label", "A quilt. Every patch is one way to split the things. " + $("count").textContent);
  showPeople(now.people);
  closeUp(now);
}

function showPeople(names) {
  $("people").replaceChildren(...names.map((name, k) => make("li", name, "p" + k)));
}

/* The patch it picked, big enough to read: a stripe for every thing. */
function closeUp(now) {
  $("closeup").hidden = !now.split;
  if (!now.split) return;
  $("closeup").replaceChildren(...now.things.map((thing) => {
    const who = now.people.findIndex((name) => now.split[name].includes(thing));
    const stripe = make("li", thing, who < 0 ? "nobody" : "p" + who);
    stripe.append(make("span", who < 0 ? "nobody can take it" : now.people[who]));
    return stripe;
  }));
  // It grows out of its patch, and settles where it doesn't hide that patch.
  const box = $("closeup"), [across, down] = quilt.middle();
  box.style.setProperty("--things", now.things.length);
  box.className = `closeup ${down < 0.5 ? "low" : "high"}`;
  const frame = box.parentElement.getBoundingClientRect();
  box.style.transformOrigin = `${frame.width * across - box.offsetLeft}px ${frame.height * down - box.offsetTop}px`;
}

/* "Try to envy someone": take one thing out of a pile, and see why you'd still keep yours. */
function check(box, now) {
  const mine = and(the(now.split[now.me])), verdict = make("p", "", "verdict");
  const [You, get, you, yours, picked] = now.me === "You" ? ["You", "get", "you", "yours", "you picked"]
    : [now.me, "gets", now.me, "theirs", "they picked"];
  verdict.setAttribute("aria-live", "polite");
  const piles = now.people.filter((other) => other !== now.me).map((other) => {
    const pile = make("p", `${other} gets`, "pile p" + now.people.indexOf(other));
    let useless = false; // things in this pile that you said you can't take
    for (const name of now.split[other]) {
      const c = now.checks.find((c) => c.other === other && c.gone === name);
      const thing = make(c ? "button" : "span", name);
      pile.append(" ", thing);
      if (!c) {
        useless = true;
        continue;
      }
      thing.type = "button";
      thing.setAttribute("aria-pressed", "false");
      thing.onclick = () => {
        box.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === thing)));
        const told = c.told.map(([better, worse]) => `${and(the(better))} over ${and(the(worse))}`);
        verdict.textContent = `Without the ${name}, ${other} has ` + (c.left.length
          ? `${and(the(c.left))}. ${You} would still keep ${yours}, because ${picked} ${and(told)}.`
          : useless ? `nothing left that ${you} could take.` : "nothing left to envy.");
      };
    }
    if (!now.split[other].length) pile.append(" nothing");
    else if (useless) pile.append(make("small", `${You} can't take the faded one, so it doesn't count.`));
    return pile;
  });
  const whose = box.id === "my-check" && You === "You" ? "" : `${You} ${get} ${mine || "nothing"}. `; // they've just read it
  box.replaceChildren(make("p", whose + "Try to envy someone: tap one thing to take it out of their pile."), ...piles, verdict);
  box.querySelector("button")?.click(); // show how it works
}

// ---------------------------------------------------------------- the example

const pause = (seconds) => new Promise((done) => setTimeout(done, seconds * 1000));

async function playExample(asked) {
  const run = (page.example = {});
  const { steps } = await (await fetch("/example")).json();
  check($("example-check"), steps.at(-1).now);
  const busy = () => run !== page.example;
  const line = (who, words) => {
    $("subtitles").hidden = false;
    $("subtitles").replaceChildren(make("strong", who), " " + words);
  };
  $("replay").hidden = true;
  if (asked === true || !calm.matches) {
    draw({ ...steps[0].now, patches: "", split: null });
    line("An example call.", "Six things, three people.");
    await pause(2.6);
    for (const [k, step] of steps.entries()) {
      if (busy()) return;
      if (k) {
        line("Fair Call:", question(steps[k - 1].said)[1]);
        await pause(2.2);
        if (busy()) return;
        line("You:", step.heard);
        await pause(1);
        if (busy()) return;
      }
      draw(step.now);
      await pause(k ? 1.6 : 2.4);
    }
  }
  if (busy()) return;
  draw(steps.at(-1).now);
  line("Fair Call:", "I've got a split I can prove is fair.");
  $("replay").hidden = false;
}

// ---------------------------------------------------------------- the call

/* What it said, as a lead-in and the question at the end. */
function question(said) {
  const sentences = said.match(/[^.?!]+[.?!]+/g) || [said];
  let start = sentences.findLastIndex((s) => s.includes("?"));
  if (start < 0) start = sentences.length - 1;
  return [sentences.slice(0, start).join("").trim(), sentences.slice(start).join("").trim()];
}

function status(text) {
  $("status").textContent = text;
}

function say(said, now) {
  // They answered out loud: light up that answer for a moment, before the next question.
  const picked = $("choices").children[now.took ?? -1];
  clearTimeout(page.next);
  if (picked && !$("choices").querySelector(".picked")) {
    picked.classList.add("picked");
    page.next = setTimeout(() => say(said, { ...now, took: null }), 450);
    return;
  }
  $("stage").classList.toggle("settled", Boolean(now.split));
  const [lead, ask] = question(said);
  $("lead").textContent = lead;
  $("ask").textContent = ask;
  if (now.people) {
    draw(now);
    offer(now);
  }
}

/* Every answer can be tapped as well as spoken. */
function offer(now) {
  const labels = {
    pick: () => [and(the(now.a)), and(the(now.b))],
    swap: () => [["Keep mine", and(now.a)], ["Swap", and(now.b)]],
  }[now.ask] || (() => now.choices.map((c) => ({
    "yes": "Yes", "no": now.stage === "cannot" ? "I can take anything" : "No", "example": "Use an example",
    "why is it fair": "Why is it fair?", "no, that's all": "That's all, thanks",
  })[c] || c));
  $("choices").className = "choices" + (now.ask ? " two" : "");
  $("choices").replaceChildren(...(now.choices.length ? labels() : []).map((label, k) => {
    const [text, more] = [label].flat();
    const button = make("button", text);
    if (more) button.append(make("span", more));
    button.type = "button";
    button.onclick = () => {
      page.socket?.send(JSON.stringify({ press: k + 1 }));
      $("choices").querySelectorAll("button").forEach((b) => (b.disabled = true));
      button.classList.add("picked");
    };
    return button;
  }));
}

/* A group: everyone gets a lane, because two people can be on the phone at once. */
function openLanes(people) {
  page.lanes = {};
  $("lanes").replaceChildren(...Object.keys(people).map((name, k) => {
    const lane = { state: make("span"), ask: make("p", "", "ask"), you: make("p", "", "you") };
    page.lanes[name] = lane;
    const item = make("li", "", "p" + k), title = make("p", "", "who");
    title.append(make("strong", name), " ", lane.state);
    item.append(title, lane.ask, lane.you);
    return item;
  }));
  for (const [name, state] of Object.entries(people)) setState(name, state);
  showPeople(Object.keys(people));
  if (!page.now) quilt.show(Object.keys(people).length, 4, "");
  view("group");
}

function setState(name, state) {
  const lane = page.lanes[name];
  lane.state.textContent = state || "waiting";
  lane.state.closest("li").classList.toggle("live", state === "on the phone");
  if (state !== "on the phone") lane.ask.textContent = lane.you.textContent = "";
}

function hearLane(news) {
  const lane = page.lanes[news.to || news.who];
  if (!lane) return;
  if (news.type === "said") {
    lane.ask.textContent = question(news.words)[1];
    lane.you.textContent = "";
    if (news.now.people) draw(news.now);
  } else if (news.words) {
    lane.you.textContent = spelled(news.words);
  }
}

/* The speech recogniser writes "the 1 that keeps food cold". */
const spelled = (words) => words.replace(/\b1\b(?![.,]?\d)/g, "one");

function watch(key, waiting = 0) {
  const socket = (page.socket = new WebSocket(`${location.origin.replace("http", "ws")}/watch/${key}`));
  socket.onmessage = ({ data }) => {
    const news = JSON.parse(data);
    if (news.type === "all") {
      if (Object.keys(news.people).length) {
        openLanes(news.people);
        if (news.now.people) draw(news.now);
        return;
      }
      const last = news.words.findLast((w) => w.to);
      if (last) say(last.words, news.now);
      status(last ? "On the phone" : page.call ? "Connecting your call" : "Ringing");
    } else if (news.type === "over") {
      finish();
    } else if (news.type === "person") {
      setState(news.name, news.state);
    } else if (page.lanes) {
      hearLane(news);
    } else if (news.type === "said") {
      say(news.words, news.now);
      status("Fair Call is talking");
    } else if (news.type === "hearing" || news.type === "heard") {
      $("you").textContent = `${news.who}: ${spelled(news.words)}`;
      $("you").classList.toggle("done", news.type === "heard");
      status(news.type === "heard" ? "Thinking" : "Listening");
    } else if (news.type === "talking") {
      status(news.on ? (news.who === "us" ? "Fair Call is talking" : "Listening") : news.who === "us" ? "Your turn" : "Thinking");
    }
  };
  // The call may not have been answered yet, or our own connection dropped. So try again for a while.
  socket.onclose = () => {
    if (page.socket === socket && waiting < 120) setTimeout(() => watch(key, waiting + 1), 1500);
  };
}

function loadTwilio() {
  return new Promise((done, failed) => {
    if (window.Twilio) return done();
    const script = make("script");
    script.src = "/site/twilio.min.js";
    script.onload = done;
    script.onerror = () => failed(new Error("The calling software didn't load."));
    document.head.append(script);
  });
}

async function startCall() {
  const attempt = (page.attempt = {}), stopped = () => attempt !== page.attempt; // they can hang up while we connect
  page.example = null;
  page.now = null;
  for (const id of ["lead", "ask", "you"]) $(id).textContent = "";
  $("choices").replaceChildren();
  $("subtitles").hidden = $("replay").hidden = $("closeup").hidden = true;
  $("mute").setAttribute("aria-pressed", "false");
  quilt.show(3, 4, "");
  showPeople(["You", "Riya", "Kabir"]);
  $("count").textContent = "Say what you share, and this shows every way to split it.";
  status("Waiting for your microphone");
  view("call");
  try {
    const sound = await navigator.mediaDevices.getUserMedia({ audio: true });
    sound.getTracks().forEach((track) => track.stop());
  } catch {
    if (stopped()) return;
    return trouble("Fair Call can't use your microphone. Allow it for this page, in your browser's address bar, then try again.");
  }
  if (stopped()) return;
  // Once we're through, small problems sort themselves out. If they don't, the call ends, and we hear about that.
  const failed = ({ code }) => stopped() || page.live
    || trouble(`The call didn't go through${code ? ` (${code})` : ""}. Try again in a minute.`);
  try {
    status("Connecting your call");
    const pass = await (await fetch("/token", { method: "POST" })).json();
    await loadTwilio();
    if (stopped()) return;
    if (pass.problem) return trouble(pass.problem);
    watch(pass.key);
    page.device = new Twilio.Device(pass.token, {
      codecPreferences: ["opus", "pcmu"], closeProtection: true, logLevel: "error", maxCallSignalingTimeoutMs: 30000,
    });
    page.device.on("error", failed);
    page.device.audio?.outgoing(false); // no beeps before or after the call
    page.device.audio?.disconnect(false);
    // The time zone tells the speech recogniser which accent to expect.
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
    const call = await page.device.connect({ params: { key: pass.key, zone } });
    call.on("error", failed);
    if (stopped()) return call.disconnect();
    page.call = call;
    call.on("accept", () => (page.live = true));
    call.on("volume", (mic, voice) => wave(Math.max(mic, voice)));
    call.on("disconnect", () => stopped() || finish());
  } catch (error) {
    failed(error);
  }
}

function hangUp() {
  page.attempt = page.call = null;
  page.live = false;
  page.socket?.close();
  page.device?.destroy();
  page.socket = page.device = null;
}

function trouble(text) {
  if ($("stage").dataset.view !== "call") return;
  hangUp();
  $("outcome").textContent = "No call this time";
  $("after").textContent = text;
  $("piles").replaceChildren();
  $("my-check").replaceChildren();
  $("again").textContent = "Try again";
  view("result");
}

function finish() {
  if (!["call", "group"].includes($("stage").dataset.view)) return;
  clearTimeout(page.next);
  hangUp();
  const now = page.now?.split ? page.now : null;
  const feels = (name) => page.lanes?.[name].state.textContent, happy = now?.people.every((name) => feels(name) === "happy with it");
  $("outcome").textContent = !now ? "The call ended early" : now.me === "You" ? "Your split" : "The split";
  $("after").textContent = !now ? "There's no split yet, and nothing was saved."
    : happy ? "Everyone is happy with it." : "It's a suggestion. Nothing is final unless everyone agrees.";
  $("piles").replaceChildren(...(now ? now.people : []).map((name, k) => {
    const pile = make("li", `${name} ${name === "You" ? "get" : "gets"} ${and(the(now.split[name])) || "nothing"}`, "p" + k);
    pile.append(make("span", !feels(name) || happy ? "." : `, and ${feels(name) === "happy with it" ? "is " : ""}${feels(name)}.`));
    return pile;
  }));
  $("my-check").replaceChildren();
  if (now) check($("my-check"), now);
  $("again").textContent = "Call again";
  view("result");
}

/* A row of stitches that rise and fall with whoever is talking. */
const stitches = Array.from({ length: 9 }, () => make("i"));
$("wave").append(...stitches);
function wave(volume) {
  stitches.forEach((stitch, k) => {
    const bend = 1 - Math.abs(k - 4) / 6;
    stitch.style.transform = `scaleY(${0.25 + Math.min(1, volume * 3) * bend * (0.6 + 0.4 * Math.random())})`;
  });
}

// ---------------------------------------------------------------- starting up

$("start").onclick = $("again").onclick = startCall;
$("replay").onclick = () => playExample(true);
$("hangup").onclick = () => (page.call ? page.call.disconnect() : finish());
$("mute").onclick = () => {
  if (!page.call) return;
  page.call.mute(!page.call.isMuted());
  $("mute").setAttribute("aria-pressed", String(page.call.isMuted()));
};

const watching = location.hash.match(/^#watch=([\w-]+)$/);
if (watching) {
  document.body.classList.add("watching"); // a call on a real phone: nothing to mute or hang up here
  status("Waiting for the call");
  quilt.show(3, 4, "");
  view("call");
  watch(watching[1]);
  fetch("/example").then((r) => r.json()).then(({ steps }) => check($("example-check"), steps.at(-1).now));
} else {
  if (document.body.dataset.calls === "off") {
    $("start").hidden = true;
    $("how").prepend("Calls from the browser are switched off right now. ");
  }
  playExample();
}
