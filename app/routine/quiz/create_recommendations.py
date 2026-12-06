from app.chat.tools.search_products.search import rerank_products
from app.core.catalogue import query_products
from app.core.behaviour.prompts.quiz import QUIZ_PRODUCT_QUERY
from app.core.behaviour.limits import QUIZ_PRODUCTS_PER_STEP as PRODUCTS_PER_STEP

def parseRoutineStep(step: dict) -> str:
   ingredients = step.get('ingredients', [])
   if isinstance(ingredients, list):
       ingredients_list = ", ".join(ingredients)
   else:
       ingredients_list = str(ingredients)
       
   step_info = QUIZ_PRODUCT_QUERY.format(
       action=step.get('action', 'N/A'), ingredients=ingredients_list, notes=step.get('notes', 'N/A'),
   )
   return step_info



def _unique_by_name(products: list) -> list:
    """The catalogue has some products under several SKUs (e.g. sizes), so the
    same product can match twice. Keep the first, best-ranked one. Names are
    compared on letters and digits only: entries differ in spacing/punctuation."""
    seen, unique = set(), []
    for p in products:
        name = (p.get("metadata") or {}).get("name") or p.get("content", "")
        key = "".join(ch for ch in name.lower() if ch.isalnum())
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


async def createRecommendations(routine: dict, product_filters=None):

    routine_steps = routine.get("routine", [])

    for step in routine_steps:
        step_instructions = parseRoutineStep(step)
        # Over-fetch so dropping duplicates still leaves a full set.
        products_data = await query_products(step_instructions, top_k=PRODUCTS_PER_STEP + 3)
        products = _unique_by_name(products_data.get("products", []))
        if product_filters is not None:
            # Same rerank as the advisor chat: products that break the
            # decision engine's flag and hold rules move down the list.
            products = rerank_products(products, product_filters, top_n=len(products))
        products = products[:PRODUCTS_PER_STEP]
        usage = products_data.get("embedding_usage")
        
        if usage:
            yield {"type": "embedding_usage", "content": usage}

        updated_step = {
            "step": step.get('step'),
            "action": step.get('action'),
            "ingredients": step.get('ingredients'), 
            "products": products,
            "notes": step.get('notes')
        }
        yield {"type": "step", "content": updated_step}

   
