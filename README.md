<div align="center">
  <img src="assets/logo.svg" alt="Cadência Voice Studio" width="520" />
  <br /><br />
  <strong>Encontre o ritmo da sua voz.</strong>
  <p>Um estúdio local para enxergar pausas, ajustar o tempo e ouvir a diferença antes de exportar.</p>
  <p><a href="#comece-a-usar">Comece a usar</a> · <a href="#como-funciona">Como funciona</a> · <a href="#limites-e-cuidados">Limites</a></p>
</div>

---

## A ideia

Uma gravação de voz ganha clareza quando quem fala pode ver onde respirou, onde parou e como ficou depois da edição. **Cadência** lê um WAV ou MP3, mostra a forma de onda e marca as pausas. Você escolhe se quer cortar silêncio nas extremidades, encurtar pausas internas e ajustar o volume; depois compara original e resultado no mesmo painel.

<div align="center">
  <img src="assets/demo.gif" alt="Animação ilustrativa da interface do Cadência com forma de onda" width="880" />
  <br /><sub>Prévia visual ilustrativa da interface. O áudio de exemplo incluído é sintético.</sub>
</div>

## No estúdio

| Etapa | O que acontece |
| :--- | :--- |
| **Importar** | Envie WAV PCM ou MP3 de até 30 MB e 30 minutos. |
| **Enxergar** | Forma de onda e pausas detectadas, com sensibilidade de −60 a −20 dB e duração mínima de 0,3 a 3 s. |
| **Ajustar** | Corte o silêncio nas pontas; opcionalmente encurte pausas internas e normalize o volume da voz. |
| **Comparar** | Escute o original e o processado antes de baixar. |
| **Exportar** | Salve em MP3 192 kb/s ou WAV PCM 16 bits, ambos a 44,1 kHz estéreo. |

<table>
<tr><td width="50%"><img src="assets/studio-preview.png" alt="Prévia ilustrativa do estúdio Cadência" /></td><td width="50%"><img src="assets/analysis-preview.png" alt="Prévia ilustrativa do painel após análise" /></td></tr>
<tr><td align="center"><sub>Estúdio</sub></td><td align="center"><sub>Análise e ajustes</sub></td></tr>
</table>

> As imagens acima são representações visuais da interface. Para avaliar o resultado de áudio, execute o app com o arquivo de demonstração em `examples/voz-exemplo.wav`.

## Comece a usar

**Requisitos:** Python 3.11+, Node.js 22+, FFmpeg e FFprobe disponíveis no `PATH`.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
uvicorn cadencia.api:app --host 127.0.0.1 --port 8000
```

Em outro terminal:

```bash
cd web
npm ci
npm run dev
```

Abra `http://127.0.0.1:5173`. Para experimentar, importe `examples/voz-exemplo.wav`: ele contém tons sintéticos e trechos de silêncio, sem voz humana. A interface se conecta à API local em `http://127.0.0.1:8000`; altere `VITE_API_URL` se a API estiver em outra porta.

## Como funciona

```mermaid
flowchart LR
    A[Áudio WAV ou MP3] --> B[FFprobe: validar]
    B --> C[FFmpeg: onda e pausas]
    C --> D[Ajustes escolhidos]
    D --> E[FFmpeg: renderizar]
    E --> F[Comparar e exportar]
```

O serviço Python usa **FastAPI** e chama FFmpeg por argumentos, sem shell. A interface usa **React, TypeScript e Vite**. O processamento roda na máquina que executa a API. Os arquivos temporários são limitados a três sessões e três exportações, expiram após 30 minutos e são removidos no encerramento do serviço. O download processado é servido uma vez, e a interface o mantém na memória do navegador para comparação e salvamento.

## Limites e cuidados

- Esta versão foi pensada para uso local, sem contas ou autenticação. Não exponha a API à internet sem uma camada de proteção.
- O ajuste de volume usa o filtro `loudnorm` em uma passagem; o nível final pode variar. Revise ouvindo a saída.
- Encurtar pausas internas pode alterar a intenção de uma fala. Fica desativado por padrão.
- O corte nas pontas usa a detecção de silêncio; ajuste os controles se ele atingir conteúdo importante.
- Não há transcrição, remoção de ruído de fundo nem edição manual de trechos nesta versão.

## Qualidade

```bash
python -m pip install -e '.[test]'
python -m pytest -q
cd web && npm ci && npm run build
```

Os testes geram tons e silêncio para verificar a detecção, o corte e o fluxo HTTP de exportação. A verificação automatizada executa testes e build a cada push ou pull request.

<div align="center"><sub>Feito por <a href="https://github.com/allyxzs">allyxzs</a> · MIT</sub></div>
