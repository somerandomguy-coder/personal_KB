# personal_KB

My notes are plain Markdown files. This turns them into a map of what I know, and lets an AI agent quiz me on it.

![A concept map: dots for ideas in machine learning, coloured by how well each one is known](docs/images/concept-map.webp)

*The real dashboard with a made-up set of notes. Colour is how well you know something, and a dashed ring means you're ready to learn it.*

- **Ask "do I know Kubernetes?"** The agent asks a few questions, works out the rest, and shows what to learn next.
- **Your words only.** The agent asks and hints, but it never writes your explanation for you.
- **You have to remember it later.** Getting it right on the day you learn it doesn't count. It asks again the next day.
- **Everything is in git,** so you can replay how your map grew, or undo any change.

## How it works

```mermaid
flowchart LR
    you([You]) <-->|questions and answers| agent[AI agent, such as Claude Code]
    agent <-->|MCP tools| pkb[pkb]
    pkb <--> notes[(Your notes: Markdown in git)]
    notes --> search[(Search index, can be rebuilt)]
    search --> pkb
    notes --> map([Concept map in your browser])
```

The code is here. Your notes live in their own private repo, so they never end up in this one.

## Before you try it

- AI agents wrote the code. I haven't read it in depth yet.
- I built it for one person, me, so expect rough edges.
- Your agent reads your notes, so they go to whoever runs that agent.
- The first search downloads a small model and can take a minute or two.

## Run it

Needs [uv](https://docs.astral.sh/uv/).

```powershell
uv tool install --editable .
pkb init C:\path\to\learning-vault
cd C:\path\to\learning-vault
claude                          # say yes to the "pkb" server, then: "map out Docker for me"
pkb serve --transport sse       # the map, at http://127.0.0.1:8787
```

## More

- [The full guide](docs/guide.md): levels, reviews, the Chinese collection, weekly wrap-ups, every command and setting
- [Use it from your phone or another computer](docs/remote.md)
- Tests: `uv run --extra dev pytest`

**Built with** Python · MCP · BM25 + vector search (FastEmbed) · FSRS for review timing

## License

[MIT](LICENSE)
