import os
import json
import logging
import requests
from bs4 import BeautifulSoup
import boto3
from decimal import Decimal
import time
import random 

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Recursos AWS
dynamodb = boto3.resource('dynamodb')
sqs = boto3.client('sqs')

# Variables de Env
TABLE_NAME = os.environ.get('TABLE_NAME')
QUEUE_URL = os.environ.get('QUEUE_URL')
TELEGRAM_TOKEN = os.environ.get('TELEGRAM_TOKEN')
CHAT_ID = os.environ.get('CHAT_ID')

table = dynamodb.Table(TABLE_NAME) if TABLE_NAME else None

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0"
]

def get_headers():
    return {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept-Language": "es-MX,es;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Referer": "https://www.google.com/"
    }

# --- CONFIGURACIÓN DE BÚSQUEDA ---
SEARCH_CONFIG = [
    {"query": "Samsung S25 ultra", "must_include": ["Ultra"], "exclude": ["Funda", "Case", "Mica", "Protector"]},
    {"query": "Laptop", "must_include": [], "exclude": ["Funda", "Mochila", "Sticker", "Teclado"]},
    {"query": "juegos nintendo switch", "must_include": [], "exclude": ["Funda", "Estuche", "Control", "Mica", "Cargador"]},
    {"query": "pantalla", "must_include": [], "exclude": []},
    {"query": "monitor", "must_include": [], "exclude": []},
    {"query": "memoria ram ddr4", "must_include": [], "exclude": ["SODIMM", "DDR5"]}
]

def send_telegram_alert(message):
    if not TELEGRAM_TOKEN or not CHAT_ID: return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        requests.post(url, data={"chat_id": CHAT_ID, "text": message}, timeout=5)
    except Exception as e:
        logger.error(f"Error Telegram: {e}")

# --- FUNCIÓN DE SCRAPING ---
def get_price_from_amazon(url):
    try:
        time.sleep(random.uniform(1.5, 3.0)) 
        response = requests.get(url, headers=get_headers(), timeout=10)
        if response.status_code != 200: return None
        
        soup = BeautifulSoup(response.content, 'html.parser')
        
        price_container = soup.find('span', {'class': 'a-price', 'data-a-size': 'xl'})
        
        if not price_container:
            price_container = soup.find('div', {'id': 'corePriceDisplay_desktop_feature_div'}) or \
                              soup.find('span', {'class': 'apexPriceToPay'})

        if price_container:
            price_whole = price_container.find('span', {'class': 'a-price-whole'})
            price_fraction = price_container.find('span', {'class': 'a-price-fraction'})
            
            if price_whole:
                price_text = "".join(filter(str.isdigit, price_whole.get_text()))
                final_price = float(price_text)
                
                if price_fraction:
                    fraction_text = "".join(filter(str.isdigit, price_fraction.get_text()))
                    if fraction_text:
                        final_price += float(fraction_text) / 100
                
                return Decimal(str(final_price))
        
        return None
                
    except Exception as e:
        logger.error(f"Error scraping {url}: {e}")
    return None

def is_valid_product(title, config):
    title_upper = title.upper()
    for word in config.get("exclude", []):
        if word.upper() in title_upper: return False
    for word in config.get("must_include", []):
        if word.upper() not in title_upper: return False
    return True

# --- PRODUCTOR CON ALERTA DE SALUD ---
def run_producer():
    logger.info("🔎 Iniciando Fase Productora...")
    alerted_503 = False # Bandera para evitar spam de alertas por ciclo

    for item_config in SEARCH_CONFIG:
        query = item_config["query"]
        logger.info(f"--- {query} ---")
        
        for page in range(1, 6): 
            search_url = f"https://www.amazon.com.mx/s?k={query.replace(' ', '+')}&page={page}"
            
            try:
                # Pausa entre páginas
                time.sleep(random.uniform(4, 9)) 
                response = requests.get(search_url, headers=get_headers(), timeout=10)
                
                # MANEJO DE BLOQUEO 503 CON ALERTA ÚNICA
                if response.status_code == 503:
                    logger.warning(f"Amazon 503 detectado en '{query}' pág {page}")
                    if not alerted_503:
                        send_telegram_alert("AVISO DE SALUD: Amazon detectó el bot (503).\nIntentando recuperación con pausas de 30s...")
                        alerted_503 = True 
                    
                    time.sleep(30)
                    continue 

                if response.status_code != 200:
                    continue

                soup = BeautifulSoup(response.content, 'html.parser')
                results = soup.find_all('div', {'data-component-type': 's-search-result'})
                
                if not results:
                    break

                count_sent = 0
                for item in results:
                    h2_tag = item.find('h2')
                    link_tag = item.find('a', {'class': 'a-link-normal s-no-outline'}) or (h2_tag.find('a') if h2_tag else None)
                    
                    if link_tag and h2_tag:
                        name = h2_tag.get_text(strip=True)
                        if is_valid_product(name, item_config):
                            full_url = f"https://www.amazon.com.mx{link_tag.get('href')}".split('/ref=')[0]
                            
                            sqs.send_message(
                                QueueUrl=QUEUE_URL,
                                MessageBody=json.dumps({"url": full_url, "name": name})
                            )
                            count_sent += 1

                logger.info(f"✅ Pág {page}: {count_sent} enviados.")
                
            except Exception as e:
                logger.error(f"Error en {query} pág {page}: {e}")

def run_consumer(sqs_event):
    logger.info(f"Iniciando Fase Consumidora...")
    for record in sqs_event['Records']:
        receive_count = int(record['attributes'].get('ApproximateReceiveCount', 1))
        data = json.loads(record['body'])
        url, name = data['url'], data['name']
        if receive_count >= 3: continue

        current_price = get_price_from_amazon(url)
        if current_price is None: raise Exception("Reintentar: No se pudo obtener precio")

        try:
            response = table.get_item(Key={'url': url})
            if 'Item' in response:
                stored = response['Item']
                last_price = stored.get('current_price')
                if last_price and current_price < last_price:
                    discount = ((last_price - current_price) / last_price) * 100
                    if discount >= 20: 
                        send_telegram_alert(f"🔥 ¡OFERTA! {name}\n📉 -{discount:.0f}%\n💰 ${last_price} -> ${current_price}\n🔗 {url}")
                
                table.update_item(
                    Key={'url': url},
                    UpdateExpression="set current_price = :p, last_checked = :t, #n = :name",
                    ExpressionAttributeNames={'#n': 'name'},
                    ExpressionAttributeValues={':p': current_price, ':t': str(time.time()), ':name': name}
                )
            else:
                table.put_item(Item={'url': url, 'name': name, 'current_price': current_price, 'first_seen': str(time.time())})
        except Exception as e:
            logger.error(f"Error DB: {e}")
            raise e

def lambda_handler(event, context):
    if 'Records' in event:
        run_consumer(event)
    else:
        run_producer()
    return {"statusCode": 200}