# MODULUS

- [flask/](flask/): Çalışan pilot sürüm (Flask + SQLite). Kullanım: [flask/BENI_OKU.md](flask/BENI_OKU.md)
- [django/](django/): Django + PostgreSQL sürümü; taşıma burada sürüyor. Kullanım: [django/README.md](django/README.md)
- [docs/](docs/): Yol haritası.

Django şablonları ve ekranları kendi klasöründedir. Flask'tan yalnızca ortak kural modülleri (`flask/modulus/` içindeki `rules`, `balance`, `db`, `sheet`, `xlsx`, `karne_pool`, `service`) içe aktarılır; böylece puanlama ve dağıtım kurallarının tek kopyası olur.
