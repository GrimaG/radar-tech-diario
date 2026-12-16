# CI de laboratorios — Radar Tech Diario

O workflow [Validar laboratorios integrados](../.github/workflows/lab-validation.yml)
roda no GitHub Actions, em runners Ubuntu com Docker, independentemente da
disponibilidade de Docker no ambiente do ChatGPT.

## Quando executa

- Push em main que altera labs, editorial/drafts/labs, ci ou o workflow.
- Pull request para main envolvendo esses caminhos.
- Agendamento diario as 09:23 UTC (06:23, horario de Brasilia), sujeito a atraso do GitHub.
- Execucao manual via GitHub Actions.

A matriz e descoberta a cada execucao em labs/*/compose.yaml e
editorial/drafts/labs/*/compose.yaml. Cada projeto tem um job independente,
nao compartilha volume com outros testes e salva logs por 14 dias.
O workflow nao modifica posts, assets ou o workflow de deploy.

## O que conta como aprovacao

Um job verde exige build real, Docker Compose valido, subida com readiness e
comportamento observavel. Os sete laboratorios atuais possuem rotinas E2E
especificas no script [ci/test-lab.sh](test-lab.sh). Cada novo laboratorio deve
incluir ci.sh com asserts E2E dentro de seu diretorio; sem isso, o job falha.

O revisor deve conferir no GitHub Actions o resultado do job do laboratorio
associado, seu SHA, sua data e os logs. Um job com erro, pendente, cancelado,
de outro SHA ou de outro projeto NAO e aprovacao. Um job verde de um laboratorio
nao aprova os outros e nao comprova correspondencia editorial, imagem, fontes,
seguranca ou renderizacao da pagina: essas etapas continuam obrigatorias.

Em alteracoes de laboratorio, rode CI no SHA da alteracao antes da publicacao.
A aprovacao editorial deve acompanhar testes reais mais recentes, README,
comandos, outputs e codigo alinhados. Nao marque labReviewVersion:4 sem todos
os criterios. O Actions nao publica automaticamente artigos.

## Diagnostico

Abra Actions > Validar laboratorios integrados > execucao > job do laboratorio.
Veja a etapa de teste e baixe o artifact lab-logs-N contendo compose.log,
containers.txt e cleanup.log, quando disponivel. Falha do job nao deve ser
reportada como publicacao concluida; registre causa, passo falho e link.

Para reproduzir localmente, com Docker instalado, execute a partir da raiz:

    bash ci/test-lab.sh labs/fundamentos-02-acid

O script executa docker compose config, build, readiness, asserts e down -v,
removendo volumes e containers do projeto isolado. Usa apenas credenciais de
laboratorio sinteticas, nunca secrets de producao. Os logs de CI podem conter
payloads ficticios e diagnosticos, nao inclua dados pessoais.

OBS: ate haver uma primeira execucao de CI verde para o SHA concreto, a
configuracao e considerada instalada, nao a validacao dos laboratorios.
