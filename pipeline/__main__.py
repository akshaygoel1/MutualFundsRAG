"""CLI dispatcher for the RAG stages.

    python -m pipeline check
    python -m pipeline load | chunk | embed | retrieve | generate | all

Not-yet-implemented stages raise NotImplementedError with their phase name.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from config.settings import APP_VERSION, CorpusViolation, reload_settings
from pipeline.stage1_load import FetchError, run as run_loading
from pipeline.stage2_chunk import run as run_chunking
from pipeline.stage3_embed import EmbeddingSetupError, run as run_embedding
from pipeline.stage4_retrieve import search as run_retrieval
from pipeline.stage5_generate import generate as run_generation


def _not_implemented(stage: str) -> None:
    raise NotImplementedError(
        f"[P0] stage '{stage}' is not implemented yet (see implementation.md)"
    )


def cmd_check() -> None:
    settings = reload_settings()
    print(f"Groww MF FAQ · v{APP_VERSION} · config check")
    print("-" * 60)
    print(f"project root : {settings.resolve('.')}")
    print(f"groq model   : {settings.groq_model}")
    print(f"embed model  : {settings.embedding_model} (dim={settings.embedding_dim})")
    print(f"chroma       : {settings.chroma_dir} (collection={settings.chroma_collection})")
    print(
        f"retrieval    : top_k={settings.top_k}, "
        f"threshold={settings.similarity_threshold}, min_chunks={settings.min_chunks}"
    )
    print(
        f"chunking     : tokens={settings.chunk_tokens}, overlap={settings.chunk_overlap}, "
        f"min_section={settings.min_section_tokens}, min_chunk={settings.min_chunk_tokens}, "
        f"mean={settings.min_mean_tokens}-{settings.max_mean_tokens}"
    )
    print(f"answer       : max_sentences={settings.max_answer_sentences}")
    print(f"groq key     : {'set' if settings.groq_api_key else 'not set (needed from P5)'}")

    print(f"corpus       : {len(settings.sources)} allow-listed URLs")
    for index, source in enumerate(settings.sources, start=1):
        print(f"  {index}. [{source.role}] {source.scheme_name}")
        print(f"     {source.url}")
    print(f"fact types   : {', '.join(settings.fact_types)}")

    print("data         :")
    for label, path in (
        ("raw", settings.raw_dir),
        ("chunks", settings.chunks_path),
        ("facts", settings.facts_path),
        ("chroma", settings.chroma_dir),
    ):
        state = "present" if path.exists() else "missing (run pipeline)"
        print(f"  {label:<7} : {path} — {state}")


def cmd_load() -> None:
    run_loading()


def cmd_chunk() -> None:
    run_chunking()


def cmd_embed() -> None:
    run_embedding()


def cmd_retrieve(question: str) -> None:
    result = run_retrieval(question)
    print(json.dumps(result.model_dump(), ensure_ascii=False, indent=2))


def cmd_generate(question: str) -> None:
    retrieval = run_retrieval(question)
    answer = run_generation(question, retrieval)
    print(json.dumps(answer.model_dump(), ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline",
        description="Groww MF FAQ — staged RAG pipeline (P0 setup)",
    )
    parser.add_argument("--version", action="version", version=APP_VERSION)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="validate settings and the 5-URL allow-list")
    sub.add_parser("load", help="Stage 1 — Loading (P1)")
    sub.add_parser("chunk", help="Stage 2 — Chunking (P2)")
    sub.add_parser("embed", help="Stage 3 — Embedding (P3)")
    sub.add_parser("all", help="run Stages 1-3 in order")
    retrieve = sub.add_parser("retrieve", help="Stage 4 — Retrieval (P4)")
    retrieve.add_argument("question", nargs="?", default=None)
    generate = sub.add_parser("generate", help="Stage 5 — Generation (P5)")
    generate.add_argument("question", nargs="?", default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "check":
            cmd_check()
        elif args.command == "load":
            cmd_load()
        elif args.command == "chunk":
            cmd_chunk()
        elif args.command == "embed":
            cmd_embed()
        elif args.command == "all":
            cmd_load()
            cmd_chunk()
            cmd_embed()
        elif args.command == "retrieve":
            if not args.question:
                print("ERROR: provide a question after 'retrieve'", file=sys.stderr)
                return 7
            cmd_retrieve(args.question)
        elif args.command == "generate":
            if not args.question:
                print("ERROR: provide a question after 'generate'", file=sys.stderr)
                return 7
            cmd_generate(args.question)
    except CorpusViolation as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except FetchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 4
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 5
    except EmbeddingSetupError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 6
    except NotImplementedError as exc:
        print(str(exc), file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
