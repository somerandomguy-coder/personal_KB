"""MCP tools for the learner's Chinese collection: capture, collect, look up, link."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from fastmcp import FastMCP

from pkb.cedict import load_dictionary, segment
from pkb.concepts import append_log, as_link, update_frontmatter
from pkb.history import History
from pkb.language_reviews import LANG_PROBE_MINUTES, LanguageReviewStore
from pkb.language_reviews import record as record_language_review
from pkb.language import (
    KINDS,
    RELATIONS,
    STATUSES,
    Collection,
    add_source,
    append_sentence,
    create_item,
    lookup,
    refresh_parts,
    set_relation,
    token_view,
)


def register_language_tools(
    mcp: FastMCP, vault_dir: Path, internal_dir: Path, history: Optional[History] = None
) -> dict[str, Callable[..., Any]]:
    hist = history or History(vault_dir, enabled=False)

    def _dict():
        return load_dictionary(internal_dir)

    @mcp.tool()
    async def pkb_capture(
        sentence: str,
        source: str,
        translation: str = "",
        collect: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Save a Chinese sentence the learner met, under its source, and collect chosen items.

        The sentence goes into 34-sentences/<source>.md verbatim. Items already collected that
        appear in it get the source added. Only the items in `collect` become new notes:
        capture is cheap, collecting every word is not. Call once without `collect` to see the
        words (with pinyin, gloss, and whether they're collected), ask the learner which are
        worth collecting, then call pkb_collect for those.

        Args:
            sentence: The sentence exactly as met (Chinese; no translation inside).
            source: Where it came from, e.g. 'HSK 2 Reader - Ch 3' or 'Chat with Wei'. One note per source.
            translation: Optional translation, the learner's own if they have one.
            collect: Items from the sentence to collect now (words, characters or a chengyu).
        """
        dictionary = _dict()
        hist.begin()
        path, block = append_sentence(vault_dir, source, sentence, translation)
        col = Collection.load(vault_dir)
        tokens = segment(sentence, dictionary, col.items)
        created, linked = [], []
        for text in collect or []:
            text = text.strip()
            if text not in sentence:
                raise ValueError(f"'{text}' is not in the sentence.")
            if text not in col.items:
                create_item(vault_dir, text, dictionary, source=source)
                created.append(text)
        col = Collection.load(vault_dir)
        for text, item in col.items.items():
            if text in sentence and text not in created and add_source(vault_dir, item, source):
                linked.append(text)
        if created:
            refresh_parts(vault_dir, created)
        append_log(vault_dir, "language.capture", f"{as_link(source)} ^{block}: {sentence}"
                   + (f" (collected {', '.join(created)})" if created else ""), "")
        hist.commit("language.capture", f"capture sentence into {source}", sentence,
                    extra=[("Pkb-Item", t) for t in created + linked])
        col = Collection.load(vault_dir)
        return {
            "saved": f"{path}#^{block}",
            "words": token_view(tokens, col, dictionary),
            "collected": created,
            "source_added_to": linked,
            "next": "Ask which uncollected words are worth keeping (the ones that cost effort), then "
                    "pkb_collect them. Don't collect every word.",
        }

    @mcp.tool()
    async def pkb_collect(
        items: list[str],
        source: Optional[str] = None,
        kind: Optional[str] = None,
    ) -> dict[str, Any]:
        """Collect words, characters or chengyu as notes in 35-language/ (pinyin and gloss filled in).

        Args:
            items: The items, e.g. ['包子', '饱'].
            source: Optional source they came from (a 34-sentences note title).
            kind: Force a kind for all items ('word', 'hanzi', 'chengyu'); default guesses
                (one character = hanzi; a 4-character idiom = chengyu).
        """
        if kind is not None and kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        dictionary = _dict()
        hist.begin()
        col = Collection.load(vault_dir)
        created, existing = [], []
        for text in items:
            text = text.strip()
            if text in col.items:
                existing.append(text)
                if source:
                    add_source(vault_dir, col.items[text], source)
                continue
            create_item(vault_dir, text, dictionary, kind=kind, source=source)
            created.append(text)
        if created:
            refresh_parts(vault_dir, created)
            append_log(vault_dir, "language.collect", ", ".join(created), "")
            hist.commit("language.collect", f"collect {', '.join(created)}", "",
                        extra=[("Pkb-Item", t) for t in created])
        col = Collection.load(vault_dir)
        return {"created": [col.items[t].summary() for t in created], "already_collected": existing}

    @mcp.tool()
    async def pkb_lookup(query: str) -> dict[str, Any]:
        """Everything about a Chinese item in the learner's own collection, in one answer.

        For Chinese text: the dictionary entry, its characters, the learner's items that
        contain it (包 -> 包子, 面包), its component family, what it's confused with, and
        every collected sentence containing it, with its source. For pinyin ('bao', 'bǎo')
        or English: the learner's items that match.

        Args:
            query: A word, character, chengyu, pinyin, or English gloss.
        """
        result = lookup(vault_dir, query, _dict())
        stats = LanguageReviewStore(vault_dir).stats(query) if result.get("collected") else None
        if stats is not None:
            result["review"] = stats.as_dict()
        return result

    @mcp.tool()
    async def pkb_language_link(
        item: str,
        relation: str,
        target: str,
        reason: str,
        remove: bool = False,
    ) -> dict[str, Any]:
        """Add (or remove) a typed link between two collected items.

        Relations: semantic_comp (饱 -> 饣), phonetic_comp (饱 -> 包), confusable_with
        (only once the learner knows both and actually mixes them up), related.
        A missing target is collected first.

        Args:
            item: The item the link starts from.
            relation: One of semantic_comp, phonetic_comp, confusable_with, related.
            target: The item it points to.
            reason: Why, in words the learner will understand later.
            remove: Remove the link instead.
        """
        if relation not in RELATIONS:
            raise ValueError(f"relation must be one of {RELATIONS}")
        dictionary = _dict()
        hist.begin()
        col = Collection.load(vault_dir)
        if item not in col.items:
            raise LookupError(f"'{item}' isn't collected. Collect it first with pkb_collect.")
        if target not in col.items and not remove:
            create_item(vault_dir, target, dictionary)
            refresh_parts(vault_dir, [target])
            col = Collection.load(vault_dir)
        changed = set_relation(vault_dir, col.items[item], relation, target, add=not remove)
        if relation == "confusable_with" and changed and target in col.items:
            set_relation(vault_dir, col.items[target], relation, item, add=not remove)
        if changed:
            verb = "remove" if remove else "add"
            append_log(vault_dir, f"language.link.{verb}", f"{as_link(item)} -{relation}-> {as_link(target)}", reason)
            hist.commit(f"language.link.{verb}", f"{verb} {item} -{relation}-> {target}", reason,
                        extra=[("Pkb-Item", item), ("Pkb-Item", target)])
        return {"changed": changed, "item": item, "relation": relation, "target": target}

    @mcp.tool()
    async def pkb_set_item_status(item: str, status: str, reason: str = "") -> dict[str, Any]:
        """Mark a collected item new, learning or known (until language reviews set it).

        Args:
            item: The collected item.
            status: 'new', 'learning' or 'known'.
            reason: Optional note on why.
        """
        if status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        col = Collection.load(vault_dir)
        if item not in col.items:
            raise LookupError(f"'{item}' isn't collected.")
        old = col.items[item].status
        if old == status:
            return {"changed": False, "status": status}
        hist.begin()
        update_frontmatter(vault_dir / col.items[item].path, {"status": status})
        append_log(vault_dir, "language.status", f"{as_link(item)} {old} → {status}", reason)
        hist.commit("language.status", f"set status {item} {old} -> {status}", reason, extra=[("Pkb-Item", item)])
        return {"changed": True, "status": status}

    @mcp.tool()
    async def pkb_record_language_review(
        item: str,
        probe: str,
        prompt: str,
        answer: str,
        grade: str,
        minutes: float = LANG_PROBE_MINUTES,
    ) -> dict[str, Any]:
        """Record the learner's answer to a language probe from pkb_review_session.

        The grade schedules the next review (FSRS) and moves the item's status:
        new -> learning on a pass, learning -> known once it holds for weeks, known ->
        learning on a miss. If the answer was another collected item, `confused_with`
        says so; when `suggest_link` is true, offer a confusable_with link.

        Args:
            item: The collected item the probe was about.
            probe: 'cloze', 'meaning' or 'produce' (from the session item).
            prompt: The probe as asked.
            answer: The learner's answer, verbatim.
            grade: 'again', 'hard', 'good' or 'easy'.
            minutes: Time spent (default 0.5).
        """
        hist.begin()
        result = record_language_review(vault_dir, item, probe, prompt, answer, grade, minutes)
        hist.commit("review.language", f"review {item}: {grade}", f"{probe}: {answer}"[:200],
                    extra=[("Pkb-Item", item)])
        return result

    return {
        "pkb_record_language_review": pkb_record_language_review,
        "pkb_capture": pkb_capture,
        "pkb_collect": pkb_collect,
        "pkb_lookup": pkb_lookup,
        "pkb_language_link": pkb_language_link,
        "pkb_set_item_status": pkb_set_item_status,
    }

