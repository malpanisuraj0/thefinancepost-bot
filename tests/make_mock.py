"""Generates offline mock data (fictional creators) shaped like Business Discovery responses."""
import json, random
from pathlib import Path

NICHES = {
 "finance": [
  ("paisa.with.priya","Priya | Money Simplified",1850000,["SIP band karne se pehle ye video dekho. Market girta hai toh units sasti milti hain - 3 galtiyan jo log panic mein karte hain.","New tax regime vs old: 12 lakh salary pe kaunsa better hai, full calculation inside."]),
  ("thestockdesk","The Stock Desk",920000,["RBI ne repo rate hold kiya - EMI, FD rates aur bond funds pe iska kya matlab hai. Simple breakdown.","Gold ETF vs Sovereign Gold Bond vs Digital gold - 2026 mein kaunsa?"]),
  ("ca.arjun.explains","CA Arjun",640000,["Credit card ka minimum due bharna = trap. 36% interest ka math dekhiye.","Term insurance lene se pehle ye 5 riders samjho, warna claim reject ho sakta hai."]),
  ("indexfundindia","Index Fund India",310000,["Nifty 50 vs Nifty Next 50 - last 15 saal ka rolling return comparison.","Emergency fund kahan rakhein? Liquid fund vs savings account vs sweep FD."]),
  ("salaryguy.in","Salary Guy",1200000,["Pehli salary aayi? 50-30-20 rule ka Indian version - rent, EMI aur SIP sab ek sheet mein.","Diwali bonus ka kya karein - 4 smart options."]),
  ("market.mitra","Market Mitra",450000,["FII selling ke beech DIIs kaise market sambhaal rahe hain - data dekhiye.","IPO allotment chance kaise badhayein - family accounts ka legal tareeka."]),
  ("nidhi.invests","Nidhi Invests",780000,["Mutual fund portfolio overlap check karna seekho - 5 funds = actually 1 fund?","Home loan prepay karein ya invest? Mera honest answer."]),
  ("crypto.kaka","Crypto Kaka",260000,["Bitcoin ETF flows aur India mein 30% tax - kya abhi bhi worth hai?","Giveaway alert! Follow karo aur 3 dosto ko tag karo."]),
 ],
 "creators": [
  ("bhukkad.bunty","Bunty Eats",2400000,["Delhi ki sabse purani chole bhature ki dukaan - 1952 se same recipe.","Rs 100 mein poora din Chandni Chowk mein - challenge accepted."]),
  ("mumbai.local.diaries","Mumbai Local Diaries",880000,["Virar fast mein seat milna = lottery. Aaj ka scene dekho.","Monsoon mein local - ek din ki kahani."]),
  ("desi.dad.jokes","Desi Dad Jokes",3100000,["Jab papa ko WiFi password chahiye ho - every Indian household.","Shaadi mein relatives ke 5 types."]),
  ("traveltheek","Travel Theek",540000,["Spiti winter road trip - minus 20 degree aur zero network.","Meghalaya ke living root bridges - ghoomne ka sahi time."]),
  ("fitwithrohan","Rohan Fitness",1300000,["Ghar pe 15 minute workout - no equipment, office walon ke liye.","Protein ke desi sources - paneer se aage."]),
  ("stylebyanu","Anu Styles",690000,["Wedding season ke 5 outfit hacks under 2000.","Thrift store haul - Sarojini Nagar edition."]),
 ],
 "tech": [
  ("ai.wala","AI Wala",980000,["Naya open-source model laptop pe chalaya - offline coding assistant setup in 10 min.","Resume ko AI se screen kaise karte hain recruiters - aur isse kaise beat karein."]),
  ("gadget.guru.hindi","Gadget Guru",2100000,["Rs 20,000 ke under best phone - camera blind test.","Foldable phone 6 mahine baad - honest review."]),
  ("codewithkavya","Kavya Codes",430000,["Python mein Excel automation - 3 ghante ka kaam 3 minute mein.","DSA vs projects - 2026 placement ke liye kya zyada important hai?"]),
  ("startup.samachar","Startup Samachar",350000,["Quick commerce war: 10-minute delivery ka unit economics samjho.","Ek Indian AI startup ne kaise 1 saal mein 100 crore ARR banaya."]),
  ("techbro.tarun","Tarun Tech",760000,["ChatGPT vs Claude vs Gemini - same prompt, 5 tasks, ek winner.","Laptop battery life double karne ke settings."]),
  ("robo.raj","Robo Raj",190000,["Ghar ka robot vacuum hack karke security camera bana diya.","Drone se Holi ka video - behind the scenes."]),
 ],
}

# Fictional transcripts; reels without one simulate "downloads disabled" (caption-only fallback)
TRANSCRIPTS = {
 "finance_4_0": "Dekho pehli salary aayi hai toh sabse pehle 50-30-20 bhool jao, India mein rent itna zyada hai ki 50% needs mein fit nahi hota. Main bolta hoon 60-20-20 karo. Aur SIP salary ke 2 din baad ki date pe lagao, taaki paisa kharch hone se pehle invest ho jaaye.",
 "finance_0_0": "Market 10% gira aur log SIP band kar rahe hain. Galti number ek: aap sasti units kharidne ka mauka chhod rahe ho. 2020 mein jisne SIP continue ki uska XIRR 3 saal mein 20% ke upar tha. Galti number do: portfolio roz check karna.",
 "finance_5_1": "IPO mein allotment chance badhane ka legal tareeka hai family ke alag alag PAN se apply karna. Lekin ek PAN se do application mat dalo, reject ho jaayegi. Retail category mein minimum lot pe hi apply karo, bada amount dalne se chance nahi badhta.",
 "finance_3_0": "Last 15 saal ka rolling return dekha toh Nifty Next 50 ne zyada return diya, lekin drawdown bhi 35% tak gaya jabki Nifty 50 ka 25 tak. Toh higher return ke saath higher volatility jhelna padega.",
 "finance_6_1": "Home loan 8.5% pe hai aur aap tax bracket 30% mein ho, toh effective rate kam hai. Lekin peace of mind bhi ek return hai. Mera rule: bonus ka aadha prepay, aadha invest.",
 "creators_2_0": "Papa: beta WiFi ka password kya hai. Main: papa router ke peeche likha hai. Papa: router kahan hai. Ye conversation har ghar mein hoti hai, 10 minute chalti hai, aur end mein password hota hai papa ka hi naam 123.",
 "creators_4_0": "Office walon ke liye 15 minute ka workout: 3 rounds, squats, push ups, plank aur lunges, 40 second kaam 20 second rest. Koi equipment nahi, bas consistency chahiye, 4 hafte mein farak dikhega.",
 "creators_0_0": "Ye dukaan 1952 se chal rahi hai aur aaj bhi wahi teesri peedhi recipe bana rahi hai. Ek plate 90 rupaye ki, aur subah 8 baje se line lagti hai.",
 "tech_1_1": "6 mahine baad foldable ka crease abhi bhi dikhta hai, lekin battery sabse badi problem hai, din ke end tak 15% bachta hai. Agar productivity chahiye toh worth it, warna normal flagship lo.",
 "tech_0_0": "Ye open source model 8GB RAM wale laptop pe offline chal raha hai. Setup sirf 3 commands ka hai, aur coding ke liye ye kaafi decent hai, internet ki zarurat hi nahi.",
 "tech_2_0": "Python ke openpyxl se maine 40 Excel files ka monthly report 3 minute mein bana diya, jo pehle 3 ghante leta tha. Code description mein hai.",
}

def build(niche, seed):
    rnd = random.Random(seed)
    out = []
    for i, (u, name, followers, caps) in enumerate(NICHES[niche]):
        typical = followers * rnd.uniform(0.15, 0.5)
        media = []
        # 2 fresh reels + older history for baseline
        for j, cap in enumerate(caps):
            boost = rnd.choice([0.6, 1.0, 1.4, 2.5, 5.0, 8.0])
            hrs = rnd.uniform(3, 22)
            views = int(typical * boost * min(1, hrs / 18 + 0.3))
            tr = TRANSCRIPTS.get(f"{niche}_{i}_{j}")
            media.append({"id": f"{niche}_{i}_{j}", "caption": cap + "\n\n#money #finance #india", "media_type": "VIDEO",
                          "mock_transcript": tr,
                          "media_product_type": "REELS", "hours_ago": round(hrs, 1),
                          "permalink": f"https://www.instagram.com/reel/MOCK{niche[:2]}{i}{j}/",
                          "view_count": views, "like_count": int(views * rnd.uniform(0.02, 0.07)),
                          "comments_count": int(views * rnd.uniform(0.0005, 0.003))})
        for k in range(8):
            media.append({"id": f"{niche}_{i}_old{k}", "caption": "older reel", "media_type": "VIDEO",
                          "media_product_type": "REELS", "hours_ago": 30 + k * 40,
                          "view_count": int(typical * rnd.uniform(0.6, 1.4)), "like_count": 1000, "comments_count": 20})
        out.append({"username": u, "name": name, "followers_count": followers, "profile_picture_url": None,
                    "media": {"data": media}})
    return out

for n in NICHES:
    Path(__file__).with_name(f"mock_{n}.json").write_text(json.dumps(build(n, sum(map(ord, n))), indent=1, ensure_ascii=False))
print("ok")
