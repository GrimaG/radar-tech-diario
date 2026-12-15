# Radar Tech Diário
Blog Astro em https://grimag.github.io/radar-tech-diario/. Node 22: npm install; npm run build. GitHub Pages usa GitHub Actions.
## Fluxo editorial
A pesquisa cria rascunhos fora de src/posts, em editorial/drafts/SLUG.md, e imagens em editorial/drafts/assets. O revisor independente verifica e corrige antes de publicar. Apenas ele deve criar novos artigos em src/posts e imagens em public/images.
Frontmatter: title, description, category, date (ISO entre aspas), minutes, tags (lista), cover ("/images/SLUG-cover.svg"), coverAlt, draft (false quando publicado), reviewed (true após revisão). Diagramas no corpo usam /radar-tech-diario/images/NOME.svg; capa é prefixada pelo base do Astro. SVGs estáticos originais, acessíveis, sem recursos externos. Não inclua HTML ativo nem segredos. Verifique duplicatas, links e deploy. Favoritos e leitura são locais. AdSense não está ativo.

## Trilha de fundamentos
Os artigos permanentes usam category: Fundamentos e foundationOrder (inteiro positivo) para aparecerem antes das notícias em ordem pedagógica. Cada laboratório deve especificar runtime, versões, links oficiais de instalação, dependências externas e comandos, ou declarar que usa apenas bibliotecas padrão; incluir estrutura de arquivos, execução e saída esperada. Não retrodate artigos para ordenar a trilha.
