# Laboratório — controle de autoridade em computer use

Este projeto ilustra **um policy enforcement point independente** e não usa o Skydive, macOS ou APIs da OpenAI. Em vez de afirmar equivalência ao stack real, demonstra invariantes verificáveis de ferramentas com efeitos no filesystem.

## Pré-requisitos
- [Python 3.12+](https://www.python.org/downloads/), sem pacotes pip: usamos somente stdlib (hashlib, hmac, secrets, threading, pathlib, os, dataclasses, unittest).
- Opcional: [Docker](https://docs.docker.com/get-docker/) + [Compose v2](https://docs.docker.com/compose/install/). Imagem fixada: `python:3.12.12-slim`.
- Diretório temporário privado de teste, sem segredos reais, sem credenciais e sem rede.

## Arquivos e contratos

| Arquivo | Responsabilidade |
|---|---|
| `guardian.py` | Action imutável, autorização explícita, allowlist de nomes e ferramentas, operação com efeitos, stop e trilha de auditoria HMAC encadeada em memória |
| `test_guardian.py` | Injeção de comandos por origem não confiável, TTL/replay, nomes, concorrência intra-processo e stop |
| `compose.yaml` | Apenas runner Python, não um simulador da arquitetura proprietária |
| `ci.sh` | Execução real de doze testes com Python no Docker |

## Rodar localmente

```bash
python3 --version
python3 -m unittest discover -v
# alternativa com Docker
docker compose config
docker compose up -d --wait
docker compose run --rm tester python -m unittest discover -v
docker compose down --volumes --remove-orphans
```

A saída **esperada** é doze testes e `OK`. O teste de concorrência dispara oito threads tentando criar o mesmo nome e exige um único sucesso; isso não é benchmark de performance. O teste de prompt injection representa texto de tela como `origin="screen"` e prova que a policy recusa sua conversão em chamada de ferramenta autorizada.

Testes adicionais verificam TTL inclusivo, limite e expiração de tokens, revogação, vínculo ao alvo, symlink, falha injetada de fsync (limpeza de arquivo real e nova tentativa) e integridade da cadeia HMAC contra alteração, reordenação e truncamento. A cabeça esperada do verificador precisa vir de fonte confiável.

## Limites

- TTL monotônico de até 300 segundos, expiração inclusiva, até 1024 aprovações pendentes; stop revoga tokens e impede emissão. Timestamps do audit log são monotônicos, não datas UTC.
- A origem é fornecida pelo host confiável, não autenticada por esta classe. O processo não impõe sandbox do SO. Origem omitida é unknown, sem autoridade. Falha na escrita tenta limpar o arquivo criado, registra rollback ou falha de limpeza e propaga OSError; falha de abertura/remoção é registrada. Leitores externos podem ver bytes parciais. Não há atomicidade entre efeito e auditoria nem garantia de recovery após crash.

- Stop só garante bloqueio após seu retorno; uma operação de I/O sob lock pode atrasá-lo. O token vincula o nome/payload, não a versão persistente do recurso.
- Token de confirmação armazenado em memória, logo não é mecanismo distribuído ou durável; uma API real precisaria de armazenamento transacional, identidade autenticada e anti-replay entre workers.
- A auditoria HMAC é uma demonstração (cresce sem limite em memória): os registros e a chave estão no mesmo processo. Persistência verificável exigiria append-only log externo, rotação de chaves e assinaturas.
- `unlink` após `is_file` não impede TOCTOU por outro processo hostil que possa modificar a pasta. O laboratório pressupõe workspace **privado**; uma execução privilegiada real usaria escopos, handle-based APIs e identidade do OS.
- `O_NOFOLLOW` não existe em todos os sistemas, e não transforma o exemplo num sandbox de segurança.
- Esta implementação não observa vídeo, não interpreta voz, não faz cliques e não reproduz as salvaguardas proprietárias do Skydive.

## Rastreabilidade
O artigo correspondente em [publicado](../../src/posts/2026-12-16-skydive-agent-safety.md) mapeia requisitos de segurança para cada função/asserção. A validação externa de produtos não deve depender somente de nossos testes didáticos.
