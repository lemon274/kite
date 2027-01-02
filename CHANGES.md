# What is new

Each release has its part here, and what starts with a dash is also shown in
Kite's Settings. The number is the one in `kite/__init__.py`.

## 2.1

- Whoever asks for a model gets it: Kite's other models leave the card by themselves once they are done, also for one that is loaded and needs more room to work. If there still isn't enough, Kite tries again with the card to itself, and then in a way that needs less.
- When another program has the card, the error says which, and apps can tell by its code, `card_full`.
- Devices in your Tailscale network can use Kite when you ask other devices for a key.

## 2.0

- Kite makes pictures and music and writes down speech. Under Add a model there are four kinds: Language, Pictures, Music and Speech to text.
- All of this is only for Linux so far. On Windows Kite still runs language models only.
- For each there are several models and sizes. Kite marks the best one for your PC, and says it of those that are too large for it.
- Apps send a prompt and get a picture or a song, or send a recording and get its text. Pictures and speech work like OpenAI's API. The README has all of it.
- For work that takes a while, apps can ask how far it is and how long it still takes, and stop it.
- A chat is never cut off for a picture or a song, nor the other way round. You or your app choose whether the language model comes back afterwards. Speech to text runs on the processor, so the card stays free.

## 1.11

- Ajax 9B says before you get it, and on its page, that it is only for the app Odysseus: its maker advises against using it in any other.

## 1.10

- Ajax 9B is among the models Kite suggests. PewDiePie made it for searching the web and for work with tools, in the app Odysseus.
- Kite knows models that come with an adapter, and never runs one without it.
- Settings no longer lists the add-ons, unless one of them doesn't work.

## 1.9

- Strata is updated under Settings as llama.cpp is, and when a new one gives trouble, one click goes back to the one before. `kite update` gets it too.
- Who gets Strata now gets v0.2.48.

## 1.8

- Agnes 3.1 Flash is among the models Kite suggests, with a size for a card of 16 GB and one for a card of 8 GB.
- So is Inkling 2 Mini, with a size that fits on a card of 16 GB as a whole.

## 1.7

- Kite's own window hardly needs the processor any more while a model loads or writes. On a fast screen it took up to two cores.
- Q alone no longer closes Kite, which took the models off the card. Ctrl+Q still does.
- The writing speed comes from a reply that is long enough to tell, and a very short wait is said in milliseconds.
- A model's page says when a request failed and why, such as a chat that is too long for the context, and how much of the context the last chat filled.
- Apps can see each model's context, and whether it looks at pictures, in the list of models. pi on another PC uses that.

## 1.6

- Temperature, Top P, Top K, Min P and the penalties can be set for each model, under Advanced. They count from the next message.
- Without that, each model uses the values its maker advises: built in for the models Kite suggests, and from Hugging Face for any other.

## 1.5

- Each size of a model says whether it fits this PC: if it does, just does, runs slowly or is too large, and how much context there is room for.
- The first screen says how large a model this PC is good for.
- Models that are a mixture of experts say so.
- Each size has its own Get it button, and the page goes to the sizes when you ask for them.
- A click on Check for updates no longer moves the page.
- Qwen4 can run on Strata, which writes and reads faster here. It has not been tried with a card on Windows yet.

## 1.4

- Qwen4 35B is among the models Kite suggests, with a size for a card of 16 GB and one for a card of 8 GB. Kite advises the one that suits the PC.
- Models that keep a large table on the disk, and models that come in several files, count only what they take of the memory.
- Models that can guess their next words can do so, under More, Write ahead. It is quicker for one that fits on the card as a whole.
- Every size its maker has can be seen from a suggested model.

## 1.3

- Strata is there on Windows too. It has not been tried with a card there yet.

## 1.2

- NemoChonk can run on another engine, Strata, which reads and writes faster.
- Compare engines measures a model's speed on each of its engines.
- Measuring the speed also says how fast a model reads.

## 1.1

- An Update button in Settings gets a newer Kite and installs it.
- Closing the window ends Kite, and nothing starts at login any more.
- Each size of a model says exactly which file it is.
- Kite shows normal memory, the disk, and what a click will do.
- Other devices can be asked for a key.
- There are light colours too.
