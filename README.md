# Keep Awake + Time Tracker

Aplicação desktop para Windows que combina controle de suspensão do sistema com rastreamento de tempo por projeto/cliente.

## Funcionalidades

- **Keep Awake** — impede que o Windows entre em modo de suspensão ou apague a tela
- **Timer** — modo contagem regressiva (com duração planejada) ou cronômetro (sem duração)
- **Worklog** — histórico diário de atividades com edição, exclusão e exportação para CSV
- **Projetos/Clientes** — histórico de projetos com filtro dinâmico no campo e tela de gerenciamento para excluir projetos antigos
- **Lembrete de água** — popup a cada 30 minutos

## Requisitos

- Windows 10 ou superior
- Python 3.10 ou superior
- Nenhuma dependência externa (somente biblioteca padrão)

## Execução

```powershell
python keep_awake.py
```

## Empacotar como executável

```powershell
pip install pyinstaller
pyinstaller --onefile --windowed keep_awake.py
# Gerado em: dist\keep_awake.exe
```

## Dados salvos

Os dados ficam em `%APPDATA%\KeepAwakeTimeTracker\`:

| Arquivo | Conteúdo |
|---|---|
| `worklog.json` | Registros de tempo agrupados por data |
| `projects.json` | Lista de projetos/clientes salvos |

A escrita é atômica (arquivo `.tmp` + `os.replace`) — sem risco de corrupção em caso de falha.

## Exportação CSV

O worklog de cada dia pode ser exportado via botão "Exportar CSV". O arquivo é gerado em UTF-8 com BOM para compatibilidade com o Excel.

## Limitações

- Somente Windows (usa `kernel32.dll` via `ctypes`)
- Sem pausa/retomada de timer em andamento
- Sem sincronização em nuvem ou relatórios entre múltiplos dias
