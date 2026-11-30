"""Base inicial de bairros de Niterói.

IMPORTANTE (honestidade dos dados):
- Os textos qualitativos abaixo vêm de conhecimento geral, NÃO verificado, e estão marcados
  com confiabilidade "baixa". Devem ser revisados pela corretora e substituídos por fontes oficiais.
- NÃO há valores de preço/m², condomínio, valorização ou liquidez aqui: esses números só entram no
  sistema via importação com fonte (POST /api/market/import) ou calculados a partir da carteira
  cadastrada (identificados como tal).
"""

NEIGHBORHOODS: dict[str, dict] = {
    "Icaraí": {"regiao": "Zona Sul", "aliases": ["icarai"],
               "perfil": "Bairro residencial adensado, com orla voltada para a Baía de Guanabara e comércio intenso."},
    "Jardim Icaraí": {"regiao": "Zona Sul", "aliases": ["jardim icarai"],
                      "perfil": "Área residencial vizinha a Icaraí, predominantemente de prédios."},
    "Santa Rosa": {"regiao": "Zona Sul", "aliases": ["santa rosa"],
                   "perfil": "Bairro residencial próximo a Icaraí, com oferta variada de apartamentos."},
    "São Francisco": {"regiao": "Zona Sul", "aliases": ["sao francisco", "são francisco"],
                      "perfil": "Bairro de perfil residencial com casas e prédios baixos, orla na Baía."},
    "Charitas": {"regiao": "Zona Sul", "aliases": ["charitas"],
                 "perfil": "Bairro à beira da Baía, com estação de catamarã para o Rio de Janeiro."},
    "Ingá": {"regiao": "Zona Sul", "aliases": ["inga", "ingá"],
             "perfil": "Bairro próximo ao Centro, com imóveis antigos e novos e acesso à orla da Boa Viagem."},
    "Boa Viagem": {"regiao": "Zona Sul", "aliases": ["boa viagem"],
                   "perfil": "Bairro próximo ao Ingá e ao MAC, com vista para a Baía."},
    "Camboinhas": {"regiao": "Região Oceânica", "aliases": ["camboinhas"],
                   "perfil": "Área de casas e condomínios próxima à praia oceânica."},
    "Piratininga": {"regiao": "Região Oceânica", "aliases": ["piratininga"],
                    "perfil": "Bairro da Região Oceânica com praia e lagoa, predominância de casas."},
    "Itaipu": {"regiao": "Região Oceânica", "aliases": ["itaipu"],
               "perfil": "Bairro da Região Oceânica com praia, lagoa e condomínios horizontais."},
    "Itacoatiara": {"regiao": "Região Oceânica", "aliases": ["itacoatiara"],
                    "perfil": "Bairro de casas, próximo a praia oceânica e área de preservação."},
    "Pendotiba": {"regiao": "Pendotiba", "aliases": ["pendotiba"],
                  "perfil": "Região de transição entre a Zona Sul e a Região Oceânica, com condomínios de casas."},
    "Região Oceânica": {"regiao": "Região Oceânica", "aliases": ["regiao oceanica", "região oceânica", "ro"],
                        "perfil": "Conjunto de bairros litorâneos voltados ao mar aberto (Camboinhas, Itaipu, etc.)."},
}

REGION_MEMBERS = {
    "Região Oceânica": ["Camboinhas", "Piratininga", "Itaipu", "Itacoatiara", "Região Oceânica"],
    "Zona Sul": ["Icaraí", "Jardim Icaraí", "Santa Rosa", "São Francisco", "Charitas", "Ingá", "Boa Viagem"],
}

GENERAL_SOURCE = "Conhecimento geral não verificado (requer validação da corretora)"
