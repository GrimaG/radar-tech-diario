# Falhas parciais e circuit breaker
> **Validação:** projeto novo, execução Docker end-to-end ainda pendente. Os outputs são esperados, não resultados medidos. Ambiente local, sem credenciais reais.

Instale [Docker Compose](https://docs.docker.com/compose/install/). Python usa apenas biblioteca padrão: [HTTP](https://docs.python.org/3/library/http.server.html), [urllib](https://docs.python.org/3/library/urllib.request.html). [Nginx upstream](https://nginx.org/en/docs/http/ngx_http_upstream_module.html).

Dois backends independentes servem catálogo, Nginx distribui HTTP, client.py usa retry budget, jitter e circuit breaker local. O gateway não faz retry oculto. service.py devolve o nome do nó para observar a distribuição. compose.yaml sobe as duas instâncias e o gateway. client.py abre circuito após duas falhas lógicas e tenta recuperar após cooldown.
```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose run --rm client
docker compose logs worker1 worker2 gateway
```
Em outro terminal, durante a execução do client:
```bash
docker compose stop worker1
docker compose stop worker2
docker compose start worker1 worker2
```
Esperado: sucessos, 502/timeout, retry, falha rápida quando circuito aberto, recuperação quando um nó volta. O breaker tem estado por processo: não reinicie o client para demonstrar half-open. Nginx pode marcar um upstream indisponível por alguns segundos; se container mudar de IP, reinicie gateway para resolver novamente seu DNS. Só GET é repetido. Deadline limita orçamento de chamadas e sleeps, mas timeouts de socket não garantem deadline absoluto em todas as fases (DNS e leitura progressiva); em produção use client com cancelamento integral. Dois workers stateless não provam CAP ou consenso; este projeto ensina falha parcial e resiliência. Adicione observabilidade, bulkheads e banco replicado em exercícios posteriores.
```bash
docker compose down
```
