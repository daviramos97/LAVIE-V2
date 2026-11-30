"""Tabela mestre oficial das 84 fragrâncias da La Vie en Parfum."""

from __future__ import annotations

from dataclasses import dataclass

CUSTO_15ML_CENT = 2024
PRECO_15ML_CENT = 3990
CUSTO_50ML_CENT = 5170
PRECO_50ML_CENT = 9990

CODIGOS_INTACTOS = {"HID60", "HID110"}


@dataclass(frozen=True)
class Fragrancia:
    nome: str
    inspiracao: str
    genero: str  # MASCULINO | FEMININO
    colecao: str
    familia_olfativa: str
    prefixo_sku: str
    codigo_15_existente: str | None = None
    codigo_50_existente: str | None = None
    eh_renomeacao: bool = False


CATALOGO_84: tuple[Fragrancia, ...] = (
    # Masculino (40)
    Fragrancia("ACE", "Lacoste L.12.12 Blanc", "MASCULINO", "SIGNATURE", "Fresh Woody", "ACE", "INT15", "INT50", eh_renomeacao=True),
    Fragrancia("ADVENTURE", "Aventus Creed", "MASCULINO", "SIGNATURE", "Fruity Woody", "ADV", "ADV15", "ADV50"),
    Fragrancia("ALTERNATIVE", "Giorgio Armani", "MASCULINO", "SIGNATURE", "Citrus Aromatic", "ALT", "ALT15", "ALT50"),
    Fragrancia("ATLAS", "Zaad", "MASCULINO", "SIGNATURE", "Fresh Woody", "ATL"),
    Fragrancia("BRAVE", "Sauvage", "MASCULINO", "SIGNATURE", "Aromatic Fougere", "BRA", "BRA15", "BRA50"),
    Fragrancia("CITY", "212 Men", "MASCULINO", "SIGNATURE", "Fresh Musk", "CIT", "CIT15", "CIT50"),
    Fragrancia("ELEGANT", "Bleu de Chanel", "MASCULINO", "SIGNATURE", "Woody Aromatic", "ELE", "ELE15", "ELE50"),
    Fragrancia("FIT", "Abercrombie", "MASCULINO", "SIGNATURE", "Woody Musk", "FIT", "FIT15", "FIT50"),
    Fragrancia("NEED", "Essencial", "MASCULINO", "SIGNATURE", "Classic Woody", "NEE", "NEE15", "NEE50"),
    Fragrancia("OLDER", "Azzaro", "MASCULINO", "SIGNATURE", "Aromatic Fougere", "OLD", "OLD15", "OLD50"),
    Fragrancia("SILENCE", "Euphoria Men", "MASCULINO", "SIGNATURE", "Woody Spicy", "SIL", "SIL15", "SIL50"),
    Fragrancia("VENTURE", "Montblanc Explorer", "MASCULINO", "SIGNATURE", "Woody Aromatic", "VEN"),
    Fragrancia("VIRTUS", "Hugo Boss Bottled", "MASCULINO", "SIGNATURE", "Woody Aromatic", "VIR", "VIR15", "VIR50"),
    Fragrancia("BARREL", "Malbec", "MASCULINO", "STRONG", "Deep Woody", "BAR", None, "BAR50"),
    Fragrancia("BARREL NOIR", "Malbec Noir", "MASCULINO", "STRONG", "Dark Woody", "BAN", "BAN15", "BAN50"),
    Fragrancia("BOLD", "Bad Boy", "MASCULINO", "STRONG", "Oriental Spicy", "BOL"),
    Fragrancia("CODE", "Armani Code", "MASCULINO", "STRONG", "Oriental Leather", "COD", "COD15", "COD50"),
    Fragrancia("ECLIPSE", "Black XS", "MASCULINO", "STRONG", "Sweet Woody", "ECL"),
    Fragrancia("HERO", "CH Men", "MASCULINO", "STRONG", "Leather Woody", "HRO"),
    Fragrancia("IMPERIUM", "Body Kouros", "MASCULINO", "STRONG", "Oriental Incense", "IMP", "IMP15", "IMP50"),
    Fragrancia("INTENSE", "Asad Bourbon", "MASCULINO", "STRONG", "Bourbon Vanilla", "ITS"),
    Fragrancia("LE BLACK", "212 VIP Black", "MASCULINO", "STRONG", "Aromatic Spicy", "LEB", "LEB15", "LEB50"),
    Fragrancia("RAVEN", "Asad", "MASCULINO", "STRONG", "Spiced Tobacco", "RAV", "RAV15", "RAV50"),
    Fragrancia("SUPREME", "Noir Extreme", "MASCULINO", "STRONG", "Spiced Gourmand", "SUP"),
    Fragrancia("TRUE MAN", "Ombré Leather", "MASCULINO", "STRONG", "Pure Leather", "TRM"),
    Fragrancia("BLACK SPEED", "Ferrari Black", "MASCULINO", "SOFT", "Fruity Fougere", "BLS", "BLS15", "BLS50-2"),
    Fragrancia("CELESTIAL", "Pegasus PdM", "MASCULINO", "SOFT", "Sweet Vanilla", "CEL"),
    Fragrancia("CITY VIP", "212 VIP Men", "MASCULINO", "SOFT", "Sweet Spicy", "CIV", "CIV15", "CIV50"),
    Fragrancia("CLOSED", "Armani Stronger With You", "MASCULINO", "SOFT", "Sweet Aromatic", "CLO", "CLO15", "CLO50"),
    Fragrancia("DAYS", "Boss in Motion", "MASCULINO", "SOFT", "Citrus Fougere", "DAY", "DAY15", "DAY50"),
    Fragrancia("GOLD", "One Million", "MASCULINO", "SOFT", "Sweet Spicy", "GOL", "GOL15", "GOL50"),
    Fragrancia("MAGNET", "Scandal Men", "MASCULINO", "SOFT", "Caramel Tonka", "MAG", "MAG15", "MAG50"),
    Fragrancia("WANTED", "Azzaro The Most Wanted", "MASCULINO", "SOFT", "Sweet Spicy", "WAN", "WAN15", "WAN50"),
    Fragrancia("BLUE SKY", "CK One", "MASCULINO", "JOY", "Fresh Citrus", "BSK", "BLS151", "BLS50"),
    Fragrancia("EXPERIENCE", "L'Eau d'Issey", "MASCULINO", "JOY", "Woody Aquatic", "EXP", "EXP15", "EXP50"),
    Fragrancia("MORNING", "Acqua di Giò", "MASCULINO", "JOY", "Fresh Marine", "MOR", None, "MN50"),
    Fragrancia("MYSELF", "Le Beau", "MASCULINO", "JOY", "Tropical Woody", "MYS"),
    Fragrancia("OCEANIC", "Polo Blue", "MASCULINO", "JOY", "Aquatic Fougere", "OCE"),
    Fragrancia("SUIT", "Invictus", "MASCULINO", "JOY", "Woody Aquatic", "SUI", "SUI15", "SUI50"),
    Fragrancia("THE BOY", "Tommy Boy", "MASCULINO", "JOY", "Citrus Aromatic", "THB"),
    # Feminino (44)
    Fragrancia("BATTLE", "Ange Ou Demon", "FEMININO", "CRUSH", "Oriental Floral", "BAT", "BAT15", "BAT50"),
    Fragrancia("BEAUTIFUL", "Good Girl", "FEMININO", "CRUSH", "Oriental Gourmand", "BEA", "BEA15", "BEA50"),
    Fragrancia("CHARM", "CH Woman", "FEMININO", "CRUSH", "Floral Praline", "CHM", "CHW15", "CHW50", eh_renomeacao=True),
    Fragrancia("CRYSTAL", "Crystal Noir Versace", "FEMININO", "CRUSH", "Spiced Coconut", "CRY"),
    Fragrancia("FREEDOM", "Libre", "FEMININO", "CRUSH", "Floral Fougere", "FRE"),
    Fragrancia("HER SILENCE", "Euphoria", "FEMININO", "CRUSH", "Oriental Floral", "HER", "HER15", "HER50"),
    Fragrancia("MATURE", "Gabriela Sabatini", "FEMININO", "CRUSH", "Floral Aldehydic", "MAT", "MAT15", "MAT50"),
    Fragrancia("NOCTURNE", "Fantasy Midnight", "FEMININO", "CRUSH", "Dark Fruity", "NOC", "NOC15", "NOC50"),
    Fragrancia("NOIR", "Black Orchid", "FEMININO", "CRUSH", "Dark Floral", "NOI"),
    Fragrancia("PASSION", "Shaghaf", "FEMININO", "CRUSH", "Oriental Oud", "PAS"),
    Fragrancia("SECRET", "L'Interdit Givenchy", "FEMININO", "CRUSH", "Dark Tuberose", "SEC"),
    Fragrancia("SERAPH", "Angel", "FEMININO", "CRUSH", "Deep Gourmand", "SER", "SER15", "SER50"),
    Fragrancia("SEXY", "212 Sexy Woman", "FEMININO", "CRUSH", "Spiced Vanilla", "SEX", "SEX15", "SEX50"),
    Fragrancia("TIMELESS", "Classique", "FEMININO", "CRUSH", "Powdery Oriental", "TIM"),
    Fragrancia("AUDACIOUS", "Insolence", "FEMININO", "DREAM", "Powdery Violet", "AUD"),
    Fragrancia("AURORA", "Fantasy", "FEMININO", "DREAM", "Sweet Gourmand", "AUR", "AUR15", "AUR50"),
    Fragrancia("BRILLIANT", "Fakhar Rose", "FEMININO", "DREAM", "Sweet Tuberose", "BRI"),
    Fragrancia("BURST", "Flowerbomb", "FEMININO", "DREAM", "Floral Oriental", "BUR"),
    Fragrancia("CANDY", "Olympéa", "FEMININO", "DREAM", "Salted Vanilla", "CAN", "CAN15", "CAN50"),
    Fragrancia("COSY", "Lady Million", "FEMININO", "DREAM", "Floral Fruity", "COS", "COS15", "COS50"),
    Fragrancia("DESIRE", "Armani You Feminino", "FEMININO", "DREAM", "Fruity Vanilla", "DES", "CLH15", "CLH50", eh_renomeacao=True),
    Fragrancia("ETERNAL", "So Scandal", "FEMININO", "DREAM", "Creamy Tuberose", "ETE", "ETE15", "ETE50"),
    Fragrancia("FAMOUS", "Fame Paco Rabanne", "FEMININO", "DREAM", "Tropical Vanilla", "FAM"),
    Fragrancia("GORGEOUS", "La Belle", "FEMININO", "DREAM", "Oriental Vanilla", "GOR"),
    Fragrancia("INFINITE", "Armani Sì", "FEMININO", "DREAM", "Chypre Fruity", "INF", "INF15", "INF50"),
    Fragrancia("MYSTIC", "Hypnôse", "FEMININO", "DREAM", "Oriental Vanilla", "MYT"),
    Fragrancia("PARADOX", "Prada Paradoxe", "FEMININO", "DREAM", "Floral Amber", "PDX"),
    Fragrancia("SWEET", "La Vie Est Belle", "FEMININO", "DREAM", "Floral Gourmand", "SWE", "SWE15", "SWE50"),
    Fragrancia("BLOOM", "Lily", "FEMININO", "SOFT", "White Floral", "BLO", "BLO15", "BLO50"),
    Fragrancia("CLASSY", "J'adore", "FEMININO", "SOFT", "Floral Fruity", "CLA", "CLA15", "CLA50"),
    Fragrancia("DELICATE", "Delina Parfums de Marly", "FEMININO", "SOFT", "Floral Rose", "DEL", "DEL15", None),
    Fragrancia("GRACE", "Chloé", "FEMININO", "SOFT", "Fresh Rose", "GRA"),
    Fragrancia("MADAME", "Coco Mademoiselle", "FEMININO", "SOFT", "Citrus Floral", "MAD", "MAD15", "MAD50"),
    Fragrancia("MY OWN", "My Way", "FEMININO", "SOFT", "Floral Tuberose", "MYO", "MYO15", None),
    Fragrancia("PARISIAN", "Paris Yves Saint Laurent", "FEMININO", "SOFT", "Classic Floral", "PARY", "PARY15", None),
    Fragrancia("ROSE", "212 VIP Rosé", "FEMININO", "SOFT", "Floral Fruity", "ROS", "ROS15", "ROS50"),
    Fragrancia("VELVET", "Flower by Kenzo", "FEMININO", "SOFT", "Powdery Floral", "VEL"),
    Fragrancia("VINTAGE", "Miss Dior", "FEMININO", "SOFT", "Chypre Floral", "VIN", "VIN15", "VIN50"),
    Fragrancia("FOREVER", "Eternity", "FEMININO", "JOY", "Fresh Floral", "FOR"),
    Fragrancia("LOTUS", "L'Eau d'Issey Feminino", "FEMININO", "JOY", "Floral Aquatic", "LOT"),
    Fragrancia("LUCKY", "Chance Eau Fraîche", "FEMININO", "JOY", "Citrus Woody", "LUC"),
    Fragrancia("MUSE", "D&G Light Blue", "FEMININO", "JOY", "Fresh Citrus", "MUS", "MUS15", "MUS50"),
    Fragrancia("PARADISE", "Paradise Garden", "FEMININO", "JOY", "Tropical Floral", "PAR", "PAR15", "PAR50"),
    Fragrancia("SUNRISE", "Acqua di Gioia", "FEMININO", "JOY", "Fresh Aquatic", "SUN"),
)
