#!/usr/bin/env python3
"""Turn spoken video and audio transcripts into a training part file.

Sources (all no login):
  YouTube transcripts   jamescalam/youtube-transcriptions        AFL-3.0
  TED talks (English)   FrancophonIA/TED_talks                   TED terms
  Podcast transcripts   hbmartin/podcast-transcript-archive      archived files

Reads from $TEMP/transcripts/:
  youtube.jsonl   one line per transcript chunk (video_id, title, text)
  ted.csv         one row per talk (title, speaker_1, transcript)
  podcast.parquet one row per episode (podcast, episode, text)
Missing files are skipped.

Writes to $TEMP/parts/transcripts.txt: plain text documents separated by
<|endoftext|>, the same shape as language.txt and knowledge.txt.

Run:
  TEMP=/tmp/cornell python tools/make_transcripts.py
"""

import csv
import json
import os
import re
import sys

TAG_RE = re.compile(r"<\|(im_start|im_end|endoftext)\|>")
SPACE_RE = re.compile(r"[ \t]+")
SENT_RE = re.compile(r"(?<=[.!?])\s+")
NOISE = ("[Music]", "[music]", "[Applause]", "[applause]", "[Laughter]",
         "[laughter]", "[inaudible]", "[silence]", "(Music)", "(Applause)",
         "(Laughter)")
CHUNK = 1800


def clean(text):
    text = TAG_RE.sub(" ", str(text or ""))
    text = text.replace("\r", " ").replace("\u00a0", " ")
    for tag in NOISE:
        text = text.replace(tag, " ")
    lines = [SPACE_RE.sub(" ", l).strip() for l in text.split("\n")]
    return SPACE_RE.sub(" ", " ".join(l for l in lines if l)).strip()


def chunks(text, size=CHUNK):
    """Split one long transcript into pieces of about `size` chars."""
    out = []
    cur = ""
    for sent in SENT_RE.split(text):
        sent = sent.strip()
        if not sent:
            continue
        while len(sent) > size:
            cut = sent[:size].rsplit(" ", 1)[0]
            if not cut:
                cut = sent[:size]
            if cur:
                out.append(cur)
                cur = ""
            out.append(cut)
            sent = sent[len(cut):].strip()
        if cur and len(cur) + 1 + len(sent) > size:
            out.append(cur)
            cur = sent
        else:
            cur = (cur + " " + sent).strip()
    if cur:
        out.append(cur)
    return out


def write_doc(g, header, body):
    doc = (header + "\n\n" + body).strip() + "\n<|endoftext|>\n"
    g.write(doc)
    return len(doc)


def from_youtube(path, g, limit):
    if not os.path.exists(path):
        print("skip youtube (no %s)" % path, flush=True)
        return 0
    vids = {}
    order = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            try:
                row = json.loads(line)
            except Exception:
                continue
            vid = row.get("video_id") or row.get("url")
            text = clean(row.get("text"))
            if not vid or not text:
                continue
            if vid not in vids:
                vids[vid] = [clean(row.get("title")), []]
                order.append(vid)
            vids[vid][1].append(text)
    n = 0
    chars = 0
    for vid in order:
        if chars >= limit:
            break
        title, parts = vids[vid]
        body = clean(" ".join(parts))
        if len(body) < 300:
            continue
        header = "Video transcript: %s" % (title or "untitled")
        for ch in chunks(body):
            if chars >= limit:
                break
            chars += write_doc(g, header, ch)
            n += 1
    print("youtube: %d chunks, %d chars" % (n, chars), flush=True)
    return chars


def from_ted(path, g, limit):
    if not os.path.exists(path):
        print("skip ted (no %s)" % path, flush=True)
        return 0
    n = 0
    chars = 0
    with open(path, "r", encoding="utf-8", errors="ignore", newline="") as f:
        for row in csv.DictReader(f):
            if chars >= limit:
                break
            body = clean(row.get("transcript"))
            if len(body) < 300:
                continue
            title = clean(row.get("title"))
            speaker = clean(row.get("speaker_1"))
            header = "Talk transcript: %s" % (title or "untitled")
            if speaker:
                header += ", by %s" % speaker
            for ch in chunks(body):
                if chars >= limit:
                    break
                chars += write_doc(g, header, ch)
                n += 1
    print("ted: %d chunks, %d chars" % (n, chars), flush=True)
    return chars


def from_podcast(path, g, limit):
    if not os.path.exists(path):
        print("skip podcast (no %s)" % path, flush=True)
        return 0
    import pyarrow.parquet as pq
    n = 0
    chars = 0
    pf = pq.ParquetFile(path)
    for batch in pf.iter_batches(batch_size=64,
                                 columns=["podcast", "episode", "text"]):
        cols = batch.column("podcast").to_pylist()
        eps = batch.column("episode").to_pylist()
        texts = batch.column("text").to_pylist()
        for pod, ep, text in zip(cols, eps, texts):
            if chars >= limit:
                break
            body = clean(text)
            if len(body) < 400:
                continue
            header = "Podcast transcript: %s" % (clean(pod) or "untitled")
            if ep and clean(ep):
                header += " - %s" % clean(ep)
            for ch in chunks(body):
                if chars >= limit:
                    break
                chars += write_doc(g, header, ch)
                n += 1
        if chars >= limit:
            break
    print("podcast: %d chunks, %d chars" % (n, chars), flush=True)
    return chars


def main():
    tmp = os.environ.get("TEMP") or "/tmp"
    src = os.path.join(tmp, "transcripts")
    parts = os.path.join(tmp, "parts")
    os.makedirs(parts, exist_ok=True)
    total = int(os.environ.get("TRANSCRIPTS_MB", "120")) * 1000 * 1000
    per = total // 3
    out_path = os.path.join(parts, "transcripts.txt")
    with open(out_path, "w", encoding="utf-8") as g:
        from_youtube(os.path.join(src, "youtube.jsonl"), g, per)
        from_ted(os.path.join(src, "ted.csv"), g, per)
        from_podcast(os.path.join(src, "podcast.parquet"), g, per)
    print("wrote %s: %d chars (%.1f MB)" % (
        out_path, os.path.getsize(out_path), os.path.getsize(out_path) / 1e6),
        flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
