# Fair Call

Ring a number, say what you need to share, answer a few "this or that?"
questions, and get a split that is **proven fair from your own answers**.

For flatmates moving out, siblings, or anyone who has to split things and would
rather not argue about it.

There are two ways to use it:

- **Solo:** you are real, and two pretend flatmates (Riya and Kabir) answer in
  the background. Good for trying it out.
- **Group:** it rings two or three real people separately, asks each one a few
  questions, then calls everyone back with one split. Nobody hears what anyone
  else said.

If someone can't take a thing ("I'm going by train"), they never get it, and it
doesn't count when they compare shares. Things nobody can take are left out.
When one thing outweighs everything else, like land, it says so and suggests
evening it out with money, because even a fair split can feel short then.

## How it works

```
caller <-> Twilio Conversation Relay <-> server.py <-> conversation.py <-> engine.py
           (speech to text and back)     (live line)    (what to say)      (what's fair)
                                                             |
                                                           ai.py
                                                    (what did they mean?)
```

The AI model only works out what the caller meant. It never decides who gets
what. The engine does that, and it only suggests a split it can prove.

**Fair** means you would not swap your share for anyone else's once any single
thing is taken out of theirs (EFX). Zero envy can't be promised: if two people
want the same fridge, only one can have it.

## Run it

```
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 play.py              # the whole call, by typing
python3 play.py group        # a whole group, typing for each person in turn
python3 -m pytest -q         # automatic checks
```

For real calls, copy `.env.example` to `.env`, fill it in, and run
`python3 server.py`. Twilio has to be able to reach it, so use a tunnel like
ngrok, or host it.

## Put it online

It needs one small server that stays awake (about 150 MB of memory). Any host
that runs a `Dockerfile` works. On Railway:

1. Make a project from this repo, and generate a domain for it.
2. Add the variables `GEMINI_API_KEY`, `TWILIO_ACCOUNT_SID`,
   `TWILIO_AUTH_TOKEN` and `TWILIO_NUMBER`. Its page says `running` when
   nothing is missing.
3. Put the domain in your own `.env` as `PUBLIC_HOST`, and run
   `python3 go_live.py`. It checks the server, then points your number at it.

## Ring a real group

Add these to `.env` and run `python3 group_call.py`. Ask everyone first if
they're happy to be called.

```
MY_NAME=Asha
GROUP=Riya:+919800000000, Kabir:+919900000000
```

It only rings the numbers in your own file. If someone doesn't pick up, it tries
again, and if they say no, it doesn't ring them any more.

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

- Small groups: phone calls handle 3 people and 3 to 9 things.
- It assumes honest answers, and that a pile is worth the sum of its parts.
- No cash payments between people yet.
- It is a suggestion, not legal advice.
