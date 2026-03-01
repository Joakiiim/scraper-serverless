# Usamos la imagen base de AWS para Lambda con Python 3.12
FROM public.ecr.aws/lambda/python:3.12

# Copiamos las dependencias
COPY requirements.txt ./

# Instalamos las librerías en la carpeta del sistema donde Lambda las busca
RUN pip install -r requirements.txt

# Copiamos el código de la función
COPY app.py ./

# Le decimos a Lambda qué función ejecutar (nombre_archivo.nombre_funcion)
CMD ["app.lambda_handler"]