# Frontend de las cámaras: la página (HTML/JS, sin build) + nginx que pasa la API al backend.
FROM nginx:1.27-alpine
RUN rm /etc/nginx/conf.d/default.conf
COPY nginx.conf /etc/nginx/conf.d/camaras.conf
COPY html/ /usr/share/nginx/html/
# Número de versión en las direcciones de app.js/estilo.css (lo pasa el CI: el tag, ej. v0.3.2)
ARG VERSION=dev
RUN sed -i "s/__VERSION__/${VERSION}/g" /usr/share/nginx/html/index.html
EXPOSE 8080
RUN nginx -t
