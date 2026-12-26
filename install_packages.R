# Instalación de paquetes requeridos para analítica epidemiológica,
# econometría de panel (errores clusterizados), modelado predictivo (tidyverts) y Shiny.

options(repos = c(CRAN = "https://cloud.r-project.org"))

required_packages <- c(
  "tidyverse",
  "broom",
  "sandwich",
  "lmtest",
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
