#!/usr/bin/env python3
"""Inventario tecnico verificavel. Nunca aprova artigos automaticamente."""
import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / ".review-audit"
REPO = os.getenv("GITHUB_REPOSITORY", "GrimaG/radar-tech-diario")
SHA = os.getenv("GITHUB_SHA", "local")
RUN = os.getenv("GITHUB_RUN_ID", "")
TOKEN = os.getenv("GH_TOKEN", "")


def api(path):
    if not TOKEN:
        raise RuntimeError("Token ausente")
    req = urllib.request.Request(
        "https://api.github.com/repos/" + REPO + "/" + path,
        headers={"Authorization": "Bearer " + TOKEN,
                 "Accept": "application/vnd.github+json",
                 "User-Agent": "radar-editorial-audit"},
    )
    with urllib.request.urlopen(req, timeout=25) as response:
        return json.load(response)


def parse(path, kind):
    text = path.read_text(encoding="utf-8")
    fm = re.match(r"\A---\s*\n(.*?)\n---\s*\n", text, re.S)
    metadata = {}
    if fm:
        for line in fm.group(1).splitlines():
            pair = re.match(r"^(\w+):\s*(.*)$", line)
            if pair:
                metadata[pair.group(1)] = pair.group(2).strip().strip('"')
    body = text[fm.end():] if fm else text
    lab_match = re.search(r"(?im)^#{2,3}\s+.*laborat[oó]rio", body)
    theory = body[:lab_match.start()] if lab_match else body
    practical = body[lab_match.start():] if lab_match else ""
    env = r"(?im)^#{2,3}\s+.*(ambiente|instala[çc][aã]o)"
    slug = path.stem
    lab_path = (ROOT / ("labs" if kind == "publicado" else "editorial/drafts/labs") / slug)
    image_names = re.findall(r"!?\[[^\]]*\]\(/radar-tech-diario/images/([^)\s]+)\)", body)
    cover = metadata.get("cover", "")
    if cover.startswith("/images/"):
        image_names.append(Path(cover).name)
    missing = [name for name in image_names
               if not (ROOT / "public/images" / name).is_file()
               and not (ROOT / "editorial/drafts/assets" / name).is_file()]
    return {
        "slug": slug, "kind": kind, "file": path.relative_to(ROOT).as_posix(),
        "reviewed": metadata.get("reviewed") == "true",
        "labReviewVersion": metadata.get("labReviewVersion", "ausente"),
        "lab_after_theory": bool(lab_match),
        "setup_inside_lab": bool(re.search(env, practical)),
        "setup_before_lab": bool(re.search(env, theory)),
        "lab": lab_path.relative_to(ROOT).as_posix() if (lab_path / "compose.yaml").is_file() else None,
        "missing_images": missing,
        "automatically_approved": False,
    }


def main():
    OUT.mkdir(exist_ok=True)
    posts = sorted((ROOT / "src/posts").glob("*.md"))
    drafts = sorted((ROOT / "editorial/drafts").glob("*.md"))
    published = {p.stem for p in posts}
    items = [parse(p, "publicado") for p in posts if p.stem not in ("boas-vindas", "sobre")]
    items += [parse(p, "rascunho") for p in drafts if p.stem not in published]
    items.sort(key=lambda x: (x["kind"] != "rascunho", x["slug"]))
    ci = None
    jobs = {}
    ci_error = None
    try:
        runs = api("actions/workflows/lab-validation.yml/runs?per_page=30")["workflow_runs"]
        candidates = [r for r in runs if r["head_sha"] == SHA and r["head_branch"] == "main"]
        if candidates:
            ci = sorted(candidates, key=lambda r: r["created_at"])[-1]
            jobs = {j["name"]: j for j in
                    api("actions/runs/" + str(ci["id"]) + "/jobs?per_page=100")["jobs"]}
        else:
            ci_error = "Sem run CI da main no mesmo HEAD; PR verde nao valida main."
    except Exception as error:
        ci_error = "Falha ao consultar API do CI: " + str(error)
    for item in items:
        name = "Teste E2E — " + item["lab"] if item["lab"] else None
        job = jobs.get(name) if name else None
        item["ci_status"] = (job.get("conclusion") or job.get("status")) if job else "sem E2E para HEAD"
        item["ci_job_url"] = job.get("html_url") if job else None

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "repository": REPO, "sha": SHA, "run_id": RUN,
        "ci_run_url": ci.get("html_url") if ci else None,
        "ci_conclusion": ci.get("conclusion") if ci else None,
        "ci_error": ci_error, "items": items,
    }
    (OUT / "inventory.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    lines = [
        "# Radar Tech — fila de revisão editorial v4",
        "",
        "> Inventário automático. NENHUM artigo é aprovado por esta auditoria.",
        "",
        "Data UTC: " + report["generated_at_utc"],
        "HEAD main: [" + SHA[:12] + "](https://github.com/" + REPO + "/commit/" + SHA + ")",
        "Run de auditoria: https://github.com/" + REPO + "/actions/runs/" + RUN,
        "CI do mesmo SHA: " + (report["ci_run_url"] or "ausente"),
        "Conclusão do CI: " + (str(report["ci_conclusion"]) if ci else "não verificada"),
        "Aviso CI: " + (ci_error or "nenhum"),
        "",
        "| Artigo | Marcador v4 | Estrutura observável | CI E2E main mesmo SHA |",
        "|---|---|---|---|",
    ]
    for item in items:
        link = "https://github.com/" + REPO + "/blob/" + SHA + "/" + item["file"]
        marker = "presente (não certificado)" if item["labReviewVersion"] == "4" else "pendente"
        structure = "teoria > Lab com ambiente" if item["lab_after_theory"] and item["setup_inside_lab"] and not item["setup_before_lab"] else "revisar estrutura"
        if item["missing_images"]:
            structure += " / imagens não encontradas"
        lines.append("| [" + item["slug"] + "](" + link + ") (" + item["kind"] + ") | " +
                     marker + " | " + structure + " | " + item["ci_status"] + " |")
    lines += [
        "",
        "## Histórico da revisão",
        "",
        "Os comentários desta issue registram os artigos realmente avaliados pela automação das 8h, decisões, commits e bloqueios. Eles sobrevivem às atualizações do inventário.",
        "O CI do SHA de um PR candidato não substitui o CI da main; verifique cada um individualmente. CI verde não é aprovação editorial.",
        "",
        "Política detalhada: https://github.com/" + REPO + "/blob/main/editorial/REVIEW_POLICY.md",
        "",
    ]
    markdown = "\n".join(lines)
    (OUT / "report.md").write_text(markdown, encoding="utf-8")
    (OUT / "issue-payload.json").write_text(json.dumps({"body": markdown}, ensure_ascii=False))
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as file:
            file.write(markdown)
    print("Artigos:", len(items), "SHA:", SHA, "CI:", report["ci_conclusion"], "erro:", ci_error)
    return 1 if ci_error and ci_error.startswith("Falha ao consultar") else 0


if __name__ == "__main__":
    sys.exit(main())
