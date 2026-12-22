The website and the installed command line tool run in different environments.

## Website

The interactive terminal calculates examples in your browser. The team example replays a recorded run without contacting a language model. It keeps its history in memory until you leave or reload the page. Commands stay on your device. The site uses local fonts and has no third-party analytics. Requests for pages or downloads may appear in server logs.

## Notebooks

eql saves local chat sessions, research notes, model responses, attached evidence and data samples on your computer. Keep `.eql/` and your SQLite files private. Backups are unencrypted. Share only material you have reviewed.

## External services

Paper searches send queries to the selected providers. Data connectors contact their configured services. Agent commands communicate with your local Ollama service. Use `eql demo` for an offline example.

## Removing data

Review the contents of your project directory before removing a notebook. Check for separate backups, exports, dataset snapshots and [research memory](/docs/memory).
