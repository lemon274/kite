# Kite

Runs models on this PC and gives your other apps one address for all of them:
language models, and models that make **pictures** and **music** or write down
**speech**. That is all it does: no chat window, and nothing is ever saved.

For language:

- **Dory 2.0**, NVIDIA's looped model, with one to four loops
- **Glimmer 1.5**, Meta's 30B model for code
- **NemoChonk Nano**, Mistral's 95B model, which lives mostly in normal memory
- **Qwen4 35B**, Alibaba's, with a size for a card of 16 GB and one for a card of 8 GB
- **Agnes 3.1 Flash**, Agnes AI's 42B model for code and tools
- **Inkling 2 Mini**, Thinking Machines' looped 26B model for code and tools
- **Ajax 9B**, PewDiePie's, for the app [Odysseus](https://github.com/odysseus-dev/odysseus) only
- any other model llama.cpp can run

For pictures, music and speech to text, Kite suggests the best open models of the
moment, each in several sizes, and says which of them fit your PC: see
[Pictures, music and speech](#pictures-music-and-speech).

Open **Kite** from the app launcher, press **Get it**, and point an app at
`http://127.0.0.1:8085/v1` with the name `dory-2.0`, `glimmer-1.5`, `nemochonk`, `qwen4`,
`agnes-3.1`, `inkling-2` or `ajax-9b`. It works like OpenAI's API and needs no key. The model loads
when an app asks for it, and leaves the card after 15 minutes without a request.

**On Windows 11** it installs in two steps: see [windows/README.md](windows/README.md).

## From the terminal

```
kite add dory-2.0          get a model; a Hugging Face link works too
kite add pictures          what there is for pictures; also music, and speech
kite remove NAME           delete one
kite list                  the models here, and what apps call them
kite load dory-2.0@4       put one on the card, here with four loops
kite speed dory-2.0        measure it; --engines does so on each engine it has
kite set dory-2.0 loops 3  change a setting
kite unload                take it off the card
kite network on            let other devices use Kite, or off
kite network key           have them give a key; no-key stops that
kite update                update llama.cpp and Strata, and check for a newer Kite
```

Kite runs while its window is open. Closing the window ends everything: the model
leaves the card, a download waits, and apps get no answer until you open it again.
Nothing starts when you log in. To have Kite without its window, such as on a PC
that serves other devices, type `kite serve`; Ctrl+C ends it.

An app can choose a setting itself, with an `@` in the model's name:
`dory-2.0@4`, `glimmer-1.5@low`. A second size of a model gets a name with its
size in it, such as `dory-2.0:q8_0`; the first keeps the plain one.

## Pictures, music and speech

Under **Add a model** there are four kinds: Language, Pictures, Music and Speech to
text. Kite marks the best model that fits this PC. The others are there too, also those
that are too large: Kite says so, and lets you get them anyway.

| | | licence |
|---|---|---|
| Pictures | Ming-Image 0.2 | MIT |
| | MiniMax H3 Image | MiniMax's own; not for the USA, the EU, the United Kingdom and South Korea |
| | Qwen-Image 2.1 Turbo, changes pictures too | not for commercial use |
| | FLUX.3 Klein, changes pictures too | FLUX's own, with limits for companies |
| | Z-Image Turbo | Apache 2.0 |
| | FLUX.2 Klein 4B, for small cards, changes pictures too | Apache 2.0 |
| Music | [ACE Music](https://acemusic.ai) V1 Flash | ACE's own, with limits for large companies |
| | MiniMax Music 3, songs with words only | MiniMax's own, with limits for companies |
| Speech to text | Cohere Transcribe 2, 14 languages | Apache 2.0 |
| | Qwen3-ASR, 30 languages | Apache 2.0 |

This is only for Linux so far; on Windows Kite still runs language models only. The two models by
MiniMax and Z-Image have not been tried yet.

Pictures run on [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp), music and
speech on [audio.cpp](https://github.com/0xShug0/audio.cpp). Kite gets them with the first model that needs them.

### What apps call

Everything is under `http://127.0.0.1:8085/v1`. Pictures and speech work like OpenAI's API,
which has nothing for music, so that address is Kite's own.

```
curl http://127.0.0.1:8085/v1/images/generations -H 'Accept: image/png' -o kite.png \
  --json '{"prompt": "A red kite over a green hill", "size": "1024x1024"}'

curl http://127.0.0.1:8085/v1/music/generations -H 'Accept: audio/*' -o song.mp3 \
  --json '{"prompt": "Calm folk, soft voice", "lyrics": "[verse]\nThe wind is high", "seconds": 60}'

curl http://127.0.0.1:8085/v1/audio/transcriptions -F file=@recording.mp3
```

| | |
|---|---|
| `GET /v1/models` | All models. `architecture.output_modalities` says what each makes: `text`, `image`, `audio`, or `transcription` for speech to text. With it come `sizes` or `max_seconds` or `languages`, `seconds` (how long one picture, or a minute of music or speech, takes here) and `loaded`. Asking loads nothing. |
| `POST /v1/images/generations` | `prompt`, and if you like `model`, `size`, `n`, `seed`, `steps`, `guidance`, `negative_prompt`, `output_format` (png, jpeg, webp). |
| `POST /v1/images/edits` | The same with one or more pictures as `image`, and maybe a `mask`, as a form or as base64 in JSON. |
| `POST /v1/music/generations` | `prompt`, and `lyrics`, `seconds`, `language`, `seed`, `output_format` (mp3, wav, flac). |
| `POST /v1/audio/transcriptions` | A form with `file`, and `language`, `response_format` (json, text, srt, vtt, verbose_json), `timestamp_granularities[]`, `stream`. |
| `GET`, `DELETE /v1/jobs/{id}` | How far a job is, and stopping it. |
| `GET`, `POST /v1/settings` | What has the card when, below. Only for apps on this PC. |
| `POST /v1/models/unload` | Takes the models off the card, or the one named as `model`, once they are done. With `"now": true` at once. Only for apps on this PC. |

Without a `model` the one that is loaded is used, or else the best one here. The answer has the
picture or the song as `b64_json`; with an `Accept` header as above it is the file itself. When the
app hangs up, the work stops.

With `"async": true` the answer is a job at once: `{"id", "status", "progress", "seconds_left", "error", ...}`.
Its status is `queued`, `loading`, `running`, `completed`, `failed` or `cancelled`. A picture under way has a small
`preview`, and a recording the `text` so far. `GET /v1/jobs/{id}/content` gives the result, `?n=1` the second
of several. It is only in memory: once fetched it is gone, and after ten minutes in any case.

Other formats than WAV need `ffmpeg`.

### Who has the card

Whoever asks for a model gets it. When the card has no room for both, the other one makes way, whether
it writes, draws or sings, but never in the middle of an answer: each waits until the other is done. That
counts for a model that is loaded too, as some need much more room while they work than while they rest.
One picture or song is made at a time.

If an engine still gets no memory, Kite starts it anew with the card to itself, and then in a way that needs
less. In that time a job's status is `queued` or `loading` again, and its progress starts from 0. Only when that
fails too is there an error, with the status 503 and `"code": "card_full"`, in the answer and in the job:

```
{"error": {"message": "ACE Music V1 Flash can't make this: the graphics card is too full for it. Blender is using 9.0 GB of it. ...", "type": "server_error", "code": "card_full", "param": null}}
```

It is then another program that has the card, or the model is too large for it. In all other errors `code` is a
number, that of the status. All of this is the same for apps on other devices.

What comes after is up to you, in Settings or from an app:

- `after`: `stay` keeps the model for pictures or music on the card, for whoever makes many. With `back` the
  language model comes back at once.
- `listen`: speech to text runs on the `processor`, so it never makes a chat or a picture wait. With `card` it goes
  there when there is room right then.
- `quiet`: after how many minutes without a request a model leaves: `5`, `15`, `60`, or `0` for never.

```
curl http://127.0.0.1:8085/v1/settings --json '{"after": "back"}'
```

## Adding a feature

Everything Kite knows about a model or an engine is a small Python file. Kite's
own are in `addons/`. Put yours in `~/.config/kite/addons/`, then run
`kite reload`. The window draws the settings by itself. A file with the same
name as one of Kite's replaces it.

A setting that becomes an option of llama.cpp:

```python
def setup(kite):
    kite.setting("experts", "Experts in normal memory", [0, 8, 16, 24], default=0, more=True,
                 models=lambda model: model.fact("expert_count"),
                 help="More of them leaves room for a longer context.",
                 args=lambda count, model: {"--n-cpu-moe": count})
```

Something that looks at every request before the model does, here a second name
for a model:

```python
def setup(kite):
    kite.on_request(coder)

def coder(request):
    if request.body.get("model") == "coder":
        request.body["model"] = "glimmer-1.5@highest"
```

A new model that needs its maker's own llama.cpp. Kite fetches exactly that
version and builds it, locked in and without a connection:

```python
from kite.addons import Git

def setup(kite):
    kite.engine("nova", "Nova's llama.cpp", kinds=["nova"], source=Git(
        "https://github.com/someone/llama.cpp.git", "0123456789abcdef0123456789abcdef01234567"))
```

What `setup(kite)` can call:

| | |
|---|---|
| `kite.setting(key, title, choices, ...)` | A choice for each model. `args(value, model)` gives options for the engine, or nothing, and changing it reloads the model. `request(value, request)` changes each request, without a reload. `models` says which models have it, `more=True` puts it under Advanced, `names=True` lists `model@choice` for apps, `table` adds rows that compare the choices. |
| `kite.engine(key, title, source, kinds)` | A program that runs models: `Release(...)` for ready-made files on GitHub, which Settings can update when their names have a `*` for the version, `Git(...)` for one to build. `models` narrows its kinds down. With `instead=True` it stands beside the usual engine, for whoever chooses it. `command(model, socket, flags)` is for a program that isn't llama.cpp, as in `addons/strata.py`. |
| `kite.flags(kinds, make)` | Options a kind of model always starts with. |
| `kite.sampling(kinds, advise)` | The temperature and the like that the maker advises, when that depends on the choices. |
| `kite.memory(kinds, count)` | How much of the card a chat takes, when Kite's own sum isn't right for it. |
| `kite.on_request(look)` | Sees each request, and may change `request.body`, also the model's name in it. |
| `kite.suggest(name, title, ...)` | A model on the first screen. With `facts`, some of what its file says of itself, Kite tells whether it fits the PC. `adapter` names a LoRA file it can't do without, and `warning` is said before one gets it. |
| `kite.media(name, title, makes, kind, sizes, ...)` | A model that makes an `"image"`, `"music"` or a `"transcript"`. Each `MediaSize` has its files and the `Way`s it can run: how much of the card and of normal memory each takes. `rank` is its place among the others. Its engine is a `kite.engine(...)` with the same `makes` and a function `make(job, link)`, as in `addons/pictures.py`. A newer, better model or engine is one more such file. |
| `kite.neighbour(unit, title, free)` | Another program that uses the card, and the command that makes it let go. |

A mistake in an add-on never stops Kite. What fails is left out: the whole file
when it can't be read, one setting when a function of it fails, or one request's
change. The reason is then under Settings, and in `kite status`.

## From other devices

Turn on **Other devices** under Settings, or type `kite network on`. Kite then
also answers at this PC's address on your network, which Settings shows, such as
`http://192.168.1.20:8085/v1`. Every device there can use it without a key, and
what they say travels unencrypted. Connections from the internet are refused.

To let in only the devices you choose, turn on **Ask them for a key** below it, or
type `kite network key`. An app on another device then gives that key as its API
key. This PC's own apps never need one. The key travels unencrypted as well, so it
keeps out who is on your network, not who can listen in on it.

With a key, devices in your **Tailscale** network can use Kite too, at this PC's Tailscale address. Without one
Kite refuses them, since some internet providers give such addresses to strangers.

If this PC's firewall (ufw) is in the way, Settings shows the command that opens it.

In Home Assistant, add the **llama.cpp** integration and give it that address, and
the key if there is one.

## Temperature and the like

Each model picks its words the way its maker advises, so there is nothing to set.
For the models Kite suggests those values are built in. For any other they come from
the model's file, or from its maker's `generation_config.json` on Hugging Face, which
Kite reads when you get the model.

To choose for yourself, open **Advanced** on the model's page: temperature, Top P,
Top K, Min P, repeat penalty and presence penalty. An empty field is the maker's
value. In a terminal it is `kite set qwen4 temperature 0.6`, and `default` instead of
a number goes back. A change counts from the next message, without loading the model
again. An app that sends its own values keeps those.
With llama.cpp, apps that speak Anthropic's way, such as Claude Code, get only the first
three: it doesn't read the others there.

## Models larger than the card

A model of many small experts, such as NemoChonk, needs only a few of them for
each word. Kite keeps them all in normal memory and lets llama.cpp move the ones
a chat uses most to the card, so it takes whatever room is free there. An add-on
suggests such a model with `spread=True`.

Before you download a model, each of its sizes says whether it fits this PC: on the
card, beside it in normal memory, just about, slowly or not at all, and how much
context there is room for. Kite works that out from the first bytes of the file and
from what is free now, so closing other programs can change it.

It holds on to that normal memory only when 10 GB stays free for other programs.
Advanced, Normal memory changes that.

Qwen4 comes in two files. The second is a table of word pairs, 11 to 20 GB, of which
each word needs a few rows. It stays on the disk, so it takes no memory, and Kite
doesn't hold on to normal memory for such a model. That goes for any model with such
a table. Some, and Qwen4 is one, also have a small part that guesses the next words.
Advanced, Write ahead turns it on. That is for models that fit on the card as a whole: for
one that is partly in normal memory it was no faster here, or slower.

| Qwen4 35B | for a card of | and normal memory of | download | wrote here, tokens/s |
|---|---|---|---|---|
| UD-Q6_K_XL | 16 GB | 64 GB | 49.5 GB | 75–92 |
| UD-IQ4_XS | 8 GB | 32 GB | 30.7 GB | 113–121 |

Both were measured on a card of 16 GB. Kept to what a card of 8 GB has,
UD-IQ4_XS wrote 62–79 tokens/s.

Agnes 3.1 Flash is built like Qwen4, and llama.cpp runs it the same way. Agnes AI has no files for
llama.cpp of its own, so Kite gets [Preyazz's](https://huggingface.co/Preyazz/Agnes-3.1-Flash-GGUF).
Kite hasn't measured it, and doesn't offer Strata for it.

| Agnes 3.1 Flash | for a card of | and normal memory of | download |
|---|---|---|---|
| Q6_K | 16 GB | 64 GB | 54.3 GB |
| IQ3_M | 8 GB | 32 GB | 30.6 GB |

Inkling 2 Mini comes in a size that fits on a card of 16 GB as a whole (UD-IQ3_XXS, 11.5 GB), and a
better one of which a part waits in normal memory there (UD-Q4_K_XL, 17.0 GB). Kite hasn't measured it either.

Ajax 9B is Qwen 3.5 9B with an adapter of 0.3 GB, which Kite gets with it and always uses. Q8_0 takes some 10 GB of
the card with a context of 32K and wrote 105–115 tokens/s on a card of 16 GB; Q4_K_M is for a card of 8 GB.

**Ajax is only for [Odysseus](https://github.com/odysseus-dev/odysseus).** It was trained for the tools of that app, and its maker
advises against using it in any other. In ordinary chat apps, such as Open WebUI, its tools may not work.

NemoChonk and Qwen4 have a second engine, [Strata](https://github.com/Niko1221/Strata). Under
Settings, Engine, you choose which one runs it. Strata is a download of 740 MB for NemoChonk and 830 MB for Qwen4, and
until it is here llama.cpp goes on. Once it is, Settings has a line for it beside llama.cpp's, which gets a newer
version and goes back to the one before. **Compare engines** measures both on your PC.
With a card of 16 GB and 64 GB of normal memory:

| NemoChonk Nano IQ2_S | llama.cpp | Strata |
|---|---|---|
| writes, tokens/s | 60–90 | 100–125 |
| reads, tokens/s | 1,200–1,700 | 3,600–4,400 |
| looks at pictures | yes | no |
| normal memory | does with less | needs about 34 GB free |

| Qwen4 35B UD-Q6_K_XL | llama.cpp | Strata |
|---|---|---|
| writes, tokens/s | 75–92 | 110–125 |
| reads, tokens/s | 1,700–2,600 | 4,700–6,300 |
| looks at pictures | yes | yes |
| normal memory | does with less | needs about 33 GB free |

Kept to 7 GB of the card, Strata wrote 81–98 tokens/s with that same file. With UD-IQ4_XS it has not been tried.

On Windows, Strata has not been tried on a PC with a card yet. For models that fit on the card as a whole
llama.cpp was as fast or faster, so Kite offers it for these two only.

## Nothing is saved

Four programs, and only two of them ever see a chat, a prompt or a recording:

```
apps ──► door ──► engine (such as llama.cpp, one for each loaded model)
          │
          └ names and numbers only ─► service ◄── window, kite in the terminal
```

- The **door** answers the apps, and the **engine** runs the model. Both are
  locked in with bubblewrap: no internet, no home folder, and no place to write
  a file. The door checks that at each start, and doesn't open if it can.
- What an engine prints could quote a chat, so it goes nowhere.
- The **service** loads, downloads and keeps the settings. It hears from the door
  which model is wanted and how fast it wrote, never what was said.
- Nothing is swapped to the disk, and a crash leaves no copy of the memory.
  Before the PC sleeps Kite takes the models off the card, since NVIDIA's driver
  would otherwise write the card's memory to `/var/tmp`.
- Only programs of this user can use the address, and pages served from this PC
  itself (`localhost`). Other web pages can't, unless you allow one. Other
  devices can't either, unless you turn that on.

Kite connects to Hugging Face and GitHub when you look for a model or a newer
version, or get something, and never otherwise.

## Installing

```
bin/install
```

It needs an NVIDIA card, `python`, `bubblewrap` and Qt 6 with `qt6-svg`; building Dory's engine
also needs `cuda`, `cmake`, `git` and `gcc`. Everything goes to `~/.local`:

| | |
|---|---|
| `~/.local/lib/kite` | the program |
| `~/.local/share/kite` | models and engines |
| `~/.config/kite` | settings and your own add-ons |

To update, press **Check for updates** and then **Update** in Settings, or type
`kite update --kite`. Kite gets the newest release from GitHub, checks it, installs
it the same way, and opens again. If the new one doesn't start, the one before comes
back. After a `git pull` you can also run `bin/install` yourself. The window follows the desktop's light or dark look, or the one you choose there.

`bin/install --remove` takes it away again and leaves models and settings alone.

## With pi

[pi](https://pi.dev) gets all of Kite's models with one line. It goes into a
terminal, not into pi itself. On Linux:

```
pi install git:github.com/lemon274/kite
```

On Windows, in PowerShell:

```
mkdir -Force "$HOME\.pi\agent\extensions" | Out-Null; irm https://raw.githubusercontent.com/lemon274/kite/main/extensions/kite.ts -OutFile "$HOME\.pi\agent\extensions\kite.ts"
```

pi's own `/login` isn't needed, and its llama.cpp entry is for another program.
Open Kite, start pi again and choose one with `/model`. Each comes with the context, thinking
and pictures it has in Kite, and what you add to Kite later is there the next time
pi starts. The models for pictures, music and speech aren't for pi, so it doesn't list them. pi needs room to work: give the model a context of 64K or more in Kite if
the card allows it. For a Kite on another PC, set `KITE_URL` to its address, such as
`http://192.168.1.20:8085/v1`, and `KITE_KEY` to its key if it asks for one. pi
learns the same from there.

## On Windows

This page is about Linux, which Kite is made for. It runs on Windows too, except
that Windows doesn't lock the models in: see [windows/README.md](windows/README.md).

## Working on it

`bin/test` runs the tests: the real service, door and sandbox, with a made-up
engine and card. The window is QML in `window/qml`, read when it opens, so
changing it needs no compiler. After any other change, run `bin/install`.
