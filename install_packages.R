# Instalación de paquetes requeridos para analítica epidemiológica,
# modelado predictivo (tidyverts) y dashboard en R Shiny.

options(repos = c(CRAN = "https://cloud.r-project.org"))

required_packages <- c(
  "tidyverse",
  "jsonlite",
  "tsibble",
  "fable",
  "fabletools",
  "feasts",
  "forecast",
  "plotly",
  "shiny",
  "bslib",
  "DT",
  "scales"
)

installed <- rownames(installed.packages())
to_install <- setdiff(required_packages, installed)

if (length(to_install) > 0) {
  message("Instalando paquetes de R: ", paste(to_install, collapse = ", "))
  install.packages(to_install, dependencies = TRUE)
} else {
  message("Todos los paquetes de R ya están instalados.")
}
