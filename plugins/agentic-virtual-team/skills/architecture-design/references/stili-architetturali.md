# Stili architetturali: quando usarli

Usa questa tabella per rendere le alternative realmente diverse e per giustificare la complessità. Una complessità senza segnali che la giustificano è over-engineering (skill `overengineering-guardrails`).

| Stile | Quando è adatto | Segnali che ne giustificano la complessità | Costi e rischi |
|---|---|---|---|
| **Monolite modulare** | Team piccolo, dominio ancora in evoluzione, un solo tipo di carico | Nessuno: è il punto di partenza | Scala per replica dell'intero processo; i confini tra moduli vanno fatti rispettare |
| **Servizi separati** | Parti con carichi o ritmi di rilascio molto diversi, più team indipendenti | Un modulo ha bisogno di scalare da solo; team che si bloccano a vicenda; requisiti di isolamento dei guasti | Rete, versioni dei contratti, dati distribuiti, osservabilità; più costo operativo |
| **Guidata dagli eventi** | Flussi asincroni, più consumatori dello stesso fatto, integrazioni | Un fatto interessa più sistemi; picchi da assorbire; ordine e ripetizioni gestibili | Coerenza finale, debug difficile, schemi degli eventi da versionare |
| **Serverless** | Carico a picchi o raro, poco codice per funzione, nessuna gestione di server | Traffico molto variabile o vicino a zero; costo a consumo conveniente | Dipendenza dal fornitore, avvio a freddo, limiti di durata, test locali più difficili |
| **A strati / esagonale** | Logica di dominio da isolare da database e interfacce | Più canali d'ingresso o più persistenze; test del dominio senza infrastruttura | Un po' di codice di collegamento in più |

## Come scegliere le alternative

1. Parti dalla più semplice che soddisfa gli scenari di qualità.
2. Aggiungi una alternativa che cambia un'ipotesi chiave (per esempio scala per servizio o costo a consumo).
3. Una terza solo se è realistica per questo progetto.
4. Per ogni stile più complesso scrivi quale segnale dei requisiti lo giustifica; se non c'è, scrivilo.
