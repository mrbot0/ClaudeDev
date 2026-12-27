variable "nome" {
  description = "Nome del contenitore, unico in tutto il provider"
  type        = string
}

variable "giorni_di_conservazione" {
  description = "Dopo quanti giorni un file si elimina"
  type        = number
}
