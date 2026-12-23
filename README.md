# Fair Call

Ring a number, say what you need to share, answer a few "this or that?"
questions, and get a split that is **proven fair from your own answers**.

For flatmates moving out, siblings, or anyone who has to split things and would
rather not argue about it.

**Status:** solo mode is built: you are real, and two pretend housemates (Riya
and Kabir) answer in the background. Calling a real group is next.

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
python3 -m pytest -q         # automatic checks
```

For real calls, copy `.env.example` to `.env`, fill it in, run
`python3 server.py`, and point your Twilio number's voice webhook at
`https://YOUR-HOST/voice`.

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
