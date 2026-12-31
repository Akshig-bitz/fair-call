# Fair Call

**Splits what you share. Proves it's fair.**

A phone agent for flatmates moving out, brothers and sisters, or anyone who has
to divide things and would rather not argue about it. It rings each person, asks
a few "this or that?" questions, and suggests a split it can prove is fair to
everyone from their own answers. Nobody has to name a price, and nobody hears
what the others said.

![The website, with a quilt where every patch is one way to split six things between three people](site/preview.jpg)

**Watch it:** [a real call, in under three minutes](https://youtu.be/kHF9ZaCEzpk).

**Try it:** press "Talk to it now" on
[fair-call-production.up.railway.app](https://fair-call-production.up.railway.app),
or ring +1 318 591 1683. You're the only real person on that call. Two pretend
flatmates, Riya and Kabir, answer in the background. Their favourite things are
always different from yours.

## With real people

It rings two or three people separately:

1. The first person says what needs sharing, and answers their questions.
2. The others answer theirs. If someone doesn't pick up, it tries again later.
3. As soon as it can prove a split, it tells each person what they'd get, and
   asks if they're happy with it.

If someone can't take a thing ("I'm going by train"), they never get it, and it
doesn't count when they compare shares. Things nobody can take are left out.
When one thing outweighs everything else, like land, it says so and suggests
evening it out with money, because even a fair split can feel short then.

## What fair means

Look at anyone else's share, and take any one thing out of it. You'd still
rather keep your own. That has to be true for every person, whichever thing you
take out. Mathematicians call this EFX: envy-free up to any item.

For three people, a split like this always exists. That was
[proven in 2020](https://arxiv.org/abs/2002.05119). For four, it's still an open
problem.

Zero envy can't be promised. If two people want the same fridge, only one of
them can have it.

## How it works

![A phone or the website talks to Twilio, Twilio talks to server.py, and conversation.py asks listen.py what people meant and engine.py what's fair](docs/how-it-works.png)

**Twilio** does the phone part:

- **Conversation Relay** carries every call. The server changes its settings
  while people talk: it waits longer when someone is listing things than when
  they answer a question, it tells the speech recogniser the names of their
  things, and it listens for the accent of where they're calling from.
- **Programmable Voice** rings everyone in a group, and tells us who didn't pick up.
- **The Voice JavaScript SDK** makes the same call work in a browser.

**The engine** (`engine.py`) is all maths. After every answer it looks for a
split that is fair whatever the unknown details turn out to be, by solving small
linear programs. Then it checks the proof again with exact fractions. If it can't
prove a split, it doesn't suggest one. When it needs to know more, it picks the
question that helps the most.

**The AI model** only helps with listening. Plain rules understand most answers.
When they aren't sure, the model is asked what the caller meant, and it has to
answer with one of a few fixed words. It is never asked who should get what.

**The quilt** on the website shows every way to split the things, one patch each.
Patches lose their colour as the answers rule them out.

## Run it on your computer

```
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 play.py              # the whole call, by typing
python3 play.py group        # a whole group, typing for each person in turn
python3 -m pytest -q         # automatic checks
```

## Put it online

It needs one small server that stays awake (about 150 MB of memory). Any host
that runs a `Dockerfile` works. On Railway:

1. Make a project from this repo, and generate a domain for it.
2. Add the variables `GEMINI_API_KEY`, `TWILIO_ACCOUNT_SID`,
   `TWILIO_AUTH_TOKEN` and `TWILIO_NUMBER`. The page `/health` says `running`
   when nothing is missing.
3. Copy `.env.example` to `.env`, fill it in with the domain as `PUBLIC_HOST`,
   and run `python3 go_live.py`. It checks the server, points your number at it,
   and makes a key for calls from the website.
4. Add the three variables it names to Railway too, and run it again to check.

## Ring people

`python3 call_me.py` rings your own phone, and shows the call on your screen.

To ring a group, ask everyone first if they're happy to be called. Then add them
to `.env` and run `python3 group_call.py`:

```
MY_NAME=Asha
GROUP=Riya:+919800000000, Kabir:+919900000000
```

It only rings the numbers in your own file. If someone says no, it doesn't ring
them any more. With `python3 group_call.py watch` you can follow the calls on
your screen. Then everyone's answers can be seen, so Fair Call says so at the
start of every call.

## Tested on made-up families

The engine never sees the hidden true feelings, only answers. 200 families per
row, all answering honestly. Repeat it with `python3 simulate.py 200`.

| People | Things | Truly fair | Questions each (average, most) |
|---|---|---|---|
| 2 | 4 | 200/200 | 4.1, 6 |
| 2 | 6 | 200/200 | 4.6, 9 |
| 2 | 8 | 200/200 | 5.4, 9 |
| 3 | 5 | 200/200 | 4.0, 7 |
| 3 | 6 | 200/200 | 4.5, 10 |
| 3 | 8 | 200/200 | 6.4, 13 |

## Limits

- 2 or 3 people, and 3 to 9 things.
- It assumes honest answers, and that a pile is worth the sum of its parts.
- No cash payments between people yet.
- English only for now.
- It is a suggestion, not legal advice.

## Thanks to

The [Twilio Voice JavaScript SDK](https://github.com/twilio/twilio-voice.js)
(Apache 2.0), and the typefaces Handjet and Anek Latin (SIL Open Font License).
Everything else here is under the MIT License.
