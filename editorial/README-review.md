# Auditoria editorial automatizada

- GitHub Actions: [Inventario editorial verificavel](https://github.com/GrimaG/radar-tech-diario/actions/workflows/editorial-audit.yml), diario 07:45 BRT, antes da revisao das 08:00.
- O script editorial/tools/review_audit.py gera JSON e relatorio MD por SHA; a [issue #2](https://github.com/GrimaG/radar-tech-diario/issues/2) registra a fila. Artifacts ficam 30 dias.
- A issue recebe o inventario no corpo. Os comentarios ficam reservados ao progresso real da revisao (artigo, SHA, CI do candidato, arquivos, commits, lacunas).
- Marcadores reviewed e labReviewVersion:4 NAO sao concedidos pelo scanner. Um CI bem-sucedido so comprova os asserts executados, nao a auditoria editorial.
- A automacao das 08:00 processa um artigo por execucao e registra resultados na issue. A de autoria das 07:00 continua independente.
- As instrucoes editoriais detalhadas anteriores foram integralmente preservadas em REVIEW_POLICY.md.
