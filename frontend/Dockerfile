FROM nginx:1.27-alpine 
#base image

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html login.html register.html dashboard.html record.html report.html favicon.svg /usr/share/nginx/html/
COPY css/ /usr/share/nginx/html/css/
COPY js/ /usr/share/nginx/html/js/
COPY assets/ /usr/share/nginx/html/assets/

EXPOSE 80
