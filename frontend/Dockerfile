# Frontend de las cámaras: la página (HTML/JS, sin build) + nginx que pasa la API al backend.
FROM nginx:1.27-alpine
RUN rm /etc/nginx/conf.d/default.conf
COPY nginx.conf /etc/nginx/conf.d/camaras.conf
COPY html/ /usr/share/nginx/html/
EXPOSE 8080
RUN nginx -t
