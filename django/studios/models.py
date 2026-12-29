import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from modulus import balance, karne_pool


class CourseQuerySet(models.QuerySet):
    def visible_to(self, user):
        # Genel koordinatör bütün stüdyoları salt izler (Flask can_view); yazma yetkileri ayrıca denetlenir.
        if user.is_superuser or Setting.objects.filter(key="genel_koordinator", value=str(user.pk)).exists():
            return self
        return self.filter(Q(coordinator=user) | Q(groups__teachers=user)).distinct()


class Course(models.Model):
    STUDIO_CODES = (*balance.STUDIOS, *balance.EXTRA)
    term = models.CharField("Dönem", max_length=60)
    studio = models.CharField("Stüdyo", max_length=4, choices=[(s, balance.title(s)) for s in STUDIO_CODES])
    coordinator = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="Koordinatör",
                                    null=True, blank=True, on_delete=models.SET_NULL)
    closed = models.BooleanField("Kapalı", default=False)
    revision = models.PositiveIntegerField(default=0, editable=False)
    published_at = models.DateTimeField("Kesinleşme", null=True, editable=False)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                     related_name="+", editable=False)
    # Hakem listesi ve başka stüdyolardan bağımsız jüri havuzu: koordinatör stüdyo için bir kez seçer.
    moderators = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="moderated_courses", blank=True)
    external_raters = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+", blank=True)
    # Flask courses ayarları: puanlama başlayınca (ilk kilitli görüş) değişmez.
    pass_mark = models.FloatField("Geçme sınırı", default=50)
    diff_threshold = models.FloatField("Hakeme gönderme puan farkı", default=15)
    vize_weight = models.FloatField("Vize ağırlığı", default=40)
    final_min = models.FloatField("Final barajı", default=35)
    # Boşsa stüdyo şablonu; yeni jüri kayıtları buradan kopyalanır.
    criteria = models.JSONField(null=True, blank=True, editable=False)
    # {"vize1": ölçütler, "vize2": ölçütler}: yalnızca finalden ayrılan vizeler. MİAK ölçümü final ölçütlerindedir.
    vize_criteria = models.JSONField(default=dict, blank=True, editable=False)
    # Öğrenciye açılan sınavlar: ["vize1", "vize2", "final"].
    released = models.JSONField(default=list, blank=True, editable=False)
    objects = CourseQuerySet.as_manager()

    class Meta:
        permissions = [("manage_karne", "Karne dönem planlarını yönetebilir"),
                       ("manage_miak", "MİAK eşlemelerini onaylayabilir"),
                       ("manage_events", "Bölüm etkinliklerini rapora alabilir"),
                       ("manage_showcase", "Sergi ve bülteni inceleyip yayımlayabilir"),
                       ("manage_surveys", "Öğrenci anketlerini hazırlayıp yayımlayabilir")]
        verbose_name = "Stüdyo"
        verbose_name_plural = "Stüdyolar"
        ordering = ["-term", "id"]
        constraints = [models.UniqueConstraint(fields=["term", "studio"], name="unique_term_studio")]

    def __str__(self):
        return f"{self.title} · {self.term}"

    @property
    def title(self):
        return balance.title(self.studio)

    @property
    def extra(self):
        """Yapı Uygulama ve Restorasyon: I–VIII ilerlemesinin dışındadır."""
        return self.studio in balance.EXTRA

    @property
    def period_key(self):
        """Kayıt dönemi. Ek proje kendi anahtarını taşır: öğrenci aynı dönemde bir stüdyo ve ek projeleri alabilir."""
        from modulus.db import academic_key
        return academic_key(self.term) + (f":{self.studio}" if self.extra else "")


class Student(models.Model):
    GENDERS = {"K": "Kız", "E": "Erkek"}
    user = models.OneToOneField(settings.AUTH_USER_MODEL, verbose_name="Giriş hesabı",
                                null=True, blank=True, on_delete=models.SET_NULL)
    number = models.CharField("Öğrenci numarası", unique=True, max_length=40)
    name = models.CharField("Ad soyad", max_length=180)
    status = models.CharField("Öğrenci durumu", max_length=12, default="active",
                              choices=list(karne_pool.STATUSES.items()))
    active = models.BooleanField("Etkin", default=True)
    # Yalnızca Karne dağıtımında grup dengesi için; Karne yetkilisi dışında kimseye gösterilmez.
    gender = models.CharField("Cinsiyet", max_length=1, blank=True, choices=list(GENDERS.items()))
    # Kendi şifresini belirleyene kadar öğrenci yalnızca şifre ekranını açabilir (Flask must_change).
    must_change = models.BooleanField(default=True, editable=False)

    class Meta:
        verbose_name = "Öğrenci"
        verbose_name_plural = "Öğrenciler"
        ordering = ["number"]

    def __str__(self):
        return f"{self.number} · {self.name}"


class Setting(models.Model):
    """Yöneticinin uygulama içinden değiştirdiği ayarlar (Flask meta tablosu)."""
    key = models.CharField(max_length=60, primary_key=True)
    value = models.CharField(max_length=200)


class ObsRecord(models.Model):
    """OBS'den aktarılan dönem sonucu (Flask karne_history)."""
    student = models.ForeignKey(Student, related_name="obs", on_delete=models.CASCADE)
    period = models.CharField(max_length=60, blank=True)
    term = models.CharField(max_length=60, blank=True)
    studio = models.CharField(max_length=4)
    grade = models.CharField(max_length=16, blank=True)
    result = models.CharField(max_length=8, choices=list(karne_pool.RESULTS.items()))
    score = models.FloatField(null=True)
    topic = models.CharField(max_length=120, blank=True)
    teachers = models.JSONField(default=list)
    unresolved = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student", "period"], name="unique_obs_period")]


class StudioChoice(models.Model):
    """Karne'de öneri yerine elle seçilen stüdyo. Boş stüdyo: bu dönem dahil değil (Flask override)."""
    student = models.ForeignKey(Student, related_name="choices", on_delete=models.CASCADE)
    period = models.CharField(max_length=60)
    studio = models.CharField(max_length=4, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["student", "period"], name="unique_choice_period")]


EXAMS = {"vize1": "1. Vize", "vize2": "2. Vize", "final": "Final"}


class StudioGroup(models.Model):
    course = models.ForeignKey(Course, related_name="groups", verbose_name="Stüdyo", on_delete=models.CASCADE)
    code = models.CharField("Grup kodu", max_length=20)
    teachers = models.ManyToManyField(settings.AUTH_USER_MODEL, verbose_name="Yürütücüler", blank=True)
    # Boşsa stüdyonun genel konusu. Karne dağıtımı aynı konuyu yineleyen öğrencileri başka gruba yönlendirir.
    topic = models.CharField("Proje konusu", max_length=120, blank=True)
    capacity = models.PositiveIntegerField("Kapasite", default=12, validators=[MinValueValidator(1)])
    # Ortak yürüyen gruplar tek birimdir (ör. "A+B"); boşsa grubun kendi kodu.
    unit = models.CharField(max_length=200, blank=True, default="")
    vize1_weight = models.PositiveSmallIntegerField(default=80, validators=[MaxValueValidator(100)])
    vize2_weight = models.PositiveSmallIntegerField(default=80, validators=[MaxValueValidator(100)])
    final_weight = models.PositiveSmallIntegerField(default=80, validators=[MaxValueValidator(100)])

    def teacher_weight(self, exam):
        return getattr(self, f"{exam}_weight")

    class Meta:
        verbose_name = "Grup"
        verbose_name_plural = "Gruplar"
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["course", "code"], name="unique_course_group"),
            models.CheckConstraint(condition=Q(capacity__gt=0), name="positive_group_capacity"),
        ]

    def __str__(self):
        return f"{self.course} · Grup {self.code}"

    @property
    def unit_key(self):
        return self.unit or self.code


class ActiveEnrollments(models.Manager):
    """Flask active_enrollments görünümü: pasif kayıt jüri, teslim, sonuç ve listelerde yer almaz."""
    def get_queryset(self):
        return super().get_queryset().filter(inactive=False)


class Enrollment(models.Model):
    course = models.ForeignKey(Course, related_name="enrollments", on_delete=models.PROTECT)
    student = models.ForeignKey(Student, on_delete=models.PROTECT)
    period = models.CharField(max_length=60, editable=False)
    group = models.ForeignKey(StudioGroup, related_name="enrollments", null=True, on_delete=models.PROTECT)
    pinned = models.BooleanField(default=False)
    # Dönem devamsızı: puanlama, bekleyen görevler ve başarı hesapları dışında; girilmiş notlar silinmez.
    absent = models.BooleanField(default=False, editable=False)
    # Kesinleşmeden sonra pasifleştirilen kayıt; teslimleri korunur, jüri kaydı yoktur.
    inactive = models.BooleanField(default=False, editable=False)
    objects = ActiveEnrollments()
    everything = models.Manager()

    class Meta:
        base_manager_name = "everything"
        ordering = ["student__number"]
        constraints = [
            models.UniqueConstraint(fields=["period", "student"], name="unique_student_period"),
            models.CheckConstraint(condition=Q(pinned=False) | Q(group__isnull=False), name="pin_requires_group"),
        ]

    def save(self, *args, **kwargs):
        self.period = self.course.period_key
        if self.group_id and self.group.course_id != self.course_id:
            raise ValueError("Grup bu stüdyoya ait değil.")
        super().save(*args, **kwargs)


KINDS = {**EXAMS, "surec": "Süreç dosyası"}


class Deadline(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE)
    kind = models.CharField(max_length=8, choices=KINDS)
    opens = models.DateTimeField(null=True)
    due = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["course", "kind"], name="unique_deadline")]


class Delivery(models.Model):
    entry = models.ForeignKey(Enrollment, on_delete=models.PROTECT)
    kind = models.CharField(max_length=8, choices=KINDS)
    extension = models.DateTimeField(null=True)
    reason = models.CharField(max_length=300, blank=True)
    pdf = models.FileField(blank=True)
    uploaded = models.DateTimeField(null=True)
    version = models.PositiveIntegerField(default=0)
    # Sergi önizlemeleri PDF'in özetine bağlıdır (Flask submissions.sha256); eski kayıtlarda ilk ihtiyaçta hesaplanır.
    sha256 = models.CharField(max_length=64, blank=True, editable=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["entry", "kind"], name="unique_delivery")]


class Jury(models.Model):
    entry = models.OneToOneField(Enrollment, on_delete=models.PROTECT)
    criteria = models.JSONField()
    documents = models.JSONField(null=True)
    midterm1 = models.FloatField(null=True)
    midterm2 = models.FloatField(null=True)
    # Yürütücünün ölçüt düzeyleri; midterm1/2 bunlardan hesaplanır. Boşsa not eski sürümde doğrudan girilmiştir.
    midterm1_levels = models.JSONField(null=True)
    midterm2_levels = models.JSONField(null=True)
    midterm1_note = models.TextField(blank=True)
    midterm2_note = models.TextField(blank=True)
    # Puanlanan vizenin ölçütleri (Course.vize_criteria kopyası); yoksa final ölçütleri.
    vize_criteria = models.JSONField(default=dict)
    # Eksik teslim gibi gerekçeli kesintiler: {"vize1": {"points": 10, "reason": "..."}}. Düzeyleri değiştirmez.
    penalties = models.JSONField(default=dict)
    # Vize sınav durumu, rules.VIZE_STATES: 0 girilmedi, 4 katıldı, 1 katılmadı, 2 mazeretli, 3 telafiye katıldı.
    midterm1_state = models.PositiveSmallIntegerField(default=0)
    midterm2_state = models.PositiveSmallIntegerField(default=0)
    # Koordinatörün gerekçeyle hakeme gönderdiği proje.
    manual_flag = models.BooleanField(default=False)
    manual_reason = models.CharField(max_length=400, blank=True)
    # Kilitlenen finalin ekip dökümü: [{"guest": 0 (yürütücü) ya da konuk, "levels": [...], "score": puan}]
    panel = models.JSONField(null=True)
    final = models.FloatField(null=True)
    reason = models.TextField(blank=True)

    def crit(self, exam="final"):
        return self.vize_criteria.get(exam) or self.criteria

    def penalty(self, exam):
        return (self.penalties.get(exam) or {}).get("points", 0)


class Review(models.Model):
    ROLES = {"team": "Final yürütücü değerlendirmesi", "first": "Bağımsız jüri 1",
             "second": "Bağımsız jüri 2", "referee": "Hakem"}
    jury = models.ForeignKey(Jury, related_name="reviews", on_delete=models.CASCADE)
    role = models.CharField(max_length=10, choices=ROLES)
    # Bağımsız görevde atanmamışsa boş; ekipte kilitleyen yürütücü.
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    levels = models.JSONField(default=list)
    # Kilitlenince yazılır. Ekip puanı ve düzeyler sınav ağırlığını içerir.
    score = models.FloatField(null=True)
    note = models.TextField(blank=True)
    version = models.PositiveIntegerField(default=0)
    locked = models.DateTimeField(null=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["jury", "role"], name="unique_jury_role"),
            models.UniqueConstraint(fields=["jury", "reviewer"], name="unique_jury_person"),
        ]


class ReviewReopen(models.Model):
    """Kilitli görüşün gerekçeyle yeniden açılması ve değerlendiricinin düzeltmesi: eski ve yeni değer, kim, ne zaman."""
    review = models.ForeignKey(Review, related_name="reopens", on_delete=models.CASCADE)
    role = models.CharField(max_length=10, choices=Review.ROLES)
    old_levels = models.JSONField()
    old_score = models.FloatField()
    old_note = models.TextField(blank=True)
    old_panel = models.JSONField(null=True)
    reason = models.CharField(max_length=600)
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", on_delete=models.PROTECT)
    opened_at = models.DateTimeField(auto_now_add=True)
    new_levels = models.JSONField(null=True)
    new_score = models.FloatField(null=True)
    relocked_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", null=True, on_delete=models.PROTECT)
    relocked_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-id"]


class JuryGuest(models.Model):
    """Grubun yürütücüsünün davet ettiği konuk jüri üyesi. Hesabı yoktur; notunu yürütücü girer."""
    course = models.ForeignKey(Course, on_delete=models.CASCADE)
    group = models.ForeignKey(StudioGroup, related_name="guests", on_delete=models.CASCADE)
    exam = models.CharField(max_length=8, choices=EXAMS, default="final")
    name = models.CharField(max_length=100)
    institution = models.CharField(max_length=150, blank=True)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", null=True, on_delete=models.SET_NULL)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class GuestEntry(models.Model):
    """Onaylanmış konuk kaydı: bütün ölçütlerde puan ya da "Bu projeye katılmadı"."""
    STATUSES = {"puan": "Puan", "katilmadi": "Katılmadı"}
    jury = models.ForeignKey(Jury, related_name="guest_entries", on_delete=models.CASCADE)
    guest = models.ForeignKey(JuryGuest, on_delete=models.PROTECT)
    status = models.CharField(max_length=10, choices=STATUSES)
    levels = models.JSONField(null=True)
    note = models.CharField(max_length=600, blank=True)
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", null=True, on_delete=models.SET_NULL)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["jury", "guest"], name="unique_guest_entry")]


class ScoreDraft(models.Model):
    """Kişisel otomatik taslak (Flask score_drafts, konuk 0): görüşün sürümünü değiştirmez, başkası göremez."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", on_delete=models.CASCADE)
    review = models.ForeignKey(Review, related_name="drafts", on_delete=models.CASCADE)
    data = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "review"], name="unique_score_draft")]


class GuestDraft(models.Model):
    """Kişisel konuk taslağı: onaylanmamış seçimler; başka kullanıcı göremez."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", on_delete=models.CASCADE)
    jury = models.ForeignKey(Jury, on_delete=models.CASCADE)
    guest = models.ForeignKey(JuryGuest, on_delete=models.CASCADE)
    data = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "jury", "guest"], name="unique_guest_draft")]


class StaffFirstLogin(models.Model):
    """Satır varsa personel ilk girişte (ya da parola sıfırlandıktan sonra) kendi parolasını belirler."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, primary_key=True, on_delete=models.CASCADE)


class PrivacyNotice(models.Model):
    """Aydınlatma metninin hangi sürümünün, kim tarafından, ne zaman okunduğunun kaydı (ispat yükü veri sorumlusunda)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="privacy_notices")
    version = models.CharField(max_length=20)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "version"], name="unique_privacy_notice")]


class AuditLog(models.Model):
    """Flask audit tablosu: kim, ne zaman, hangi işlemi yaptı."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    action = models.CharField(max_length=80)
    detail = models.CharField(max_length=500, blank=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-id"]


def log(user, action, detail=""):
    AuditLog.objects.create(user=user if user and user.is_authenticated else None, action=action[:80],
                            detail=str(detail)[:500])


class MiakHistory(models.Model):
    """Flask miak_history: her satır bir dönem için yapılan MiAK işlemini ve o andaki ölçütleri saklar."""
    ACTIONS = ("edit", "save", "submit", "withdraw", "return", "approve")
    course = models.ForeignKey(Course, related_name="miak_history", on_delete=models.CASCADE)
    action = models.CharField(max_length=10, choices=[(a, a) for a in ACTIONS])
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    actor_name = models.CharField(max_length=200)
    actor_mode = models.CharField(max_length=20)
    reason = models.TextField(blank=True)
    criteria = models.JSONField()
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]


class ImprovementNote(models.Model):
    """MiAK iyileştirme notu: aynı stüdyonun sonraki döneminde gösterilir."""
    course = models.ForeignKey(Course, related_name="improvement_notes", on_delete=models.CASCADE)
    code = models.CharField(max_length=10)
    note = models.CharField(max_length=600)
    owner = models.CharField(max_length=100, blank=True)
    due = models.CharField(max_length=10, blank=True)
    proof = models.CharField(max_length=300, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["course", "code"], name="unique_course_note")]


class Department(models.Model):
    """Anabilim dalı. Sistem yöneticisi açar; koordinatörü kendi derslerini ekler ve hocalara atar."""
    name = models.CharField(max_length=120, unique=True)
    head = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="departments")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class MiakCurriculum(models.Model):
    """Stüdyo dışındaki ders ve o dönemki MİAK bilgileri. Lisans dersleri bölüm matrisinde yer alır."""
    LEVELS = {"lisans": "Lisans", "lisansustu": "Lisansüstü"}
    KINDS = ("Zorunlu", "Seçmeli")
    term = models.CharField(max_length=60)
    code = models.CharField(max_length=40)
    title = models.CharField(max_length=500)
    kind = models.CharField(max_length=10)
    level = models.CharField(max_length=12, choices=list(LEVELS.items()), default="lisans")
    # Hoca girene kadar boş; kod listesi virgülle ("IV.1, IV.5").
    outcomes = models.CharField(max_length=200, blank=True)
    contribution = models.CharField(max_length=500, blank=True)
    # Yeterlilikler başka dönem ya da dersten geldiyse kaynağı; hoca kaydedince temizlenir.
    copied_from = models.CharField(max_length=120, blank=True)
    department = models.ForeignKey(Department, null=True, on_delete=models.SET_NULL, related_name="lessons")
    teachers = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="lessons", blank=True)
    # Öğrenci teslim bağlantısı: hoca açar, süresi dolunca kapanır.
    token = models.CharField(max_length=32, blank=True)
    due = models.DateTimeField(null=True)

    class Meta:
        ordering = ["term", "kind", "code"]
        constraints = [models.UniqueConstraint(fields=["term", "code"], name="unique_curriculum")]

    def __str__(self):
        return f"{self.code} · {self.title}"

    @property
    def codes(self):
        return [c for c in self.outcomes.split(", ") if c]


class LessonFile(models.Model):
    """Ders dosyası: hocanın yüklediği belge ya da öğrencinin teslimi. Öğrenci teslimi seçilene kadar kategorisizdir.
    Stüdyo dışındaki derslerde orta örnek istenmez; vize ve finalin iyi ve sınırda geçer örnekleri yeterlidir."""
    CATEGORIES = {"izlence": "Ders izlencesi", "sorular": "Sınav ve ödev soruları",
                  "vize_high": "Vize · iyi örnek", "vize_pass": "Vize · sınırda geçer örnek",
                  "final_high": "Final · iyi örnek", "final_pass": "Final · sınırda geçer örnek"}
    SAMPLES = ("vize_high", "vize_pass", "final_high", "final_pass")
    lesson = models.ForeignKey(MiakCurriculum, related_name="files", on_delete=models.PROTECT)
    category = models.CharField(max_length=10, blank=True, choices=list(CATEGORIES.items()))
    student = models.ForeignKey(Student, null=True, on_delete=models.PROTECT, related_name="lesson_files")
    title = models.CharField(max_length=120, blank=True)
    filename = models.CharField(max_length=120)
    stored = models.FileField(upload_to="dersler/%Y")
    size = models.PositiveBigIntegerField()
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class Survey(models.Model):
    """Dönem sonu öğrenci anketi. Sorumlusu hazırlar, açar ve kapatır; cevapları yalnızca sistem yöneticisi görür."""
    title = models.CharField(max_length=150)
    intro = models.CharField(max_length=1000, blank=True)
    term = models.CharField(max_length=60)
    courses = models.ManyToManyField(Course, related_name="surveys")
    outcomes = models.BooleanField(default=True)  # stüdyonun kendi MİAK yeterlilikleri de sorulur
    questions = models.JSONField(default=list)  # 1–5 arası puanlanan ifadeler
    texts = models.JSONField(default=list)  # yazılı cevap istenen sorular
    codes = models.JSONField(default=dict)  # açılınca donar: {stüdyo kimliği: yeterlilik kodları}
    opened_at = models.DateTimeField(null=True)
    closed_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"{self.title} · {self.term}"

    @property
    def state(self):
        return "closed" if self.closed_at else "open" if self.opened_at else "draft"


class SurveyDone(models.Model):
    """Yalnızca kimin katıldığı: ikinci cevabı önler. Cevaba bağlanan hiçbir alan ve saat tutulmaz."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    survey = models.ForeignKey(Survey, related_name="done", on_delete=models.CASCADE)
    entry = models.ForeignKey(Enrollment, related_name="+", on_delete=models.CASCADE)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["survey", "entry"], name="unique_survey_entry")]


class SurveyAnswer(models.Model):
    """Adsız cevap. Kimlik rastgeledir, saat yoktur; sıra numarasından kişiye gidilemez."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    survey = models.ForeignKey(Survey, related_name="answers", on_delete=models.PROTECT)
    course = models.ForeignKey(Course, related_name="+", on_delete=models.PROTECT)
    data = models.JSONField()

    class Meta:
        ordering = ["id"]


class ActivitySource(models.Model):
    """Etkinliklerin çekildiği yer: bölüm sitesinin duyuru sayfası ya da bölümün Instagram hesabı (resmî API)."""
    KINDS = {"site": "Web sitesi", "instagram": "Instagram"}
    kind = models.CharField(max_length=10, choices=list(KINDS.items()))
    url = models.URLField(max_length=500, blank=True)
    token = models.TextField(blank=True)  # ekranda ve işlem kayıtlarında gösterilmez
    token_at = models.DateTimeField(null=True)
    checked_at = models.DateTimeField(null=True)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["id"]


class Activity(models.Model):
    """Bölüm etkinliği. Çekilen kayıt öneridir; yalnızca "rapor" durumundakiler MİAK raporuna girer."""
    KINDS = {"seminer": "Seminer, konferans, söyleşi", "sergi": "Sergi", "atolye": "Atölye, çalıştay",
             "gezi": "Teknik gezi", "yarisma": "Yarışma, ödül", "diger": "Diğer"}
    STATES = {"oneri": "Öneri", "rapor": "Raporda", "gec": "Alınmadı"}
    title = models.CharField(max_length=300)
    kind = models.CharField(max_length=10, blank=True, choices=list(KINDS.items()))
    date = models.DateField(null=True)
    place = models.CharField(max_length=150, blank=True)
    text = models.TextField(blank=True)
    url = models.URLField(max_length=1000, blank=True)
    state = models.CharField(max_length=6, choices=list(STATES.items()), default="oneri")
    # Aynı duyuru ikinci kez önerilmesin; elle eklenende boş.
    external = models.CharField(max_length=64, null=True, unique=True)
    source = models.CharField(max_length=10, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-id"]


FILE_CATEGORIES = {"kaynak": "Stüdyo kaynakları", "surec": "Ara jüri ve süreç notları", "miak": "MiAK örnek projesi"}


class CourseFile(models.Model):
    """Flask files: stüdyo kaynağı, süreç belgesi ya da MiAK örneğine elle eklenen dosya. Özgün ad yalnızca burada."""
    course = models.ForeignKey(Course, related_name="files", on_delete=models.CASCADE)
    unit = models.CharField(max_length=200)
    group = models.ForeignKey(StudioGroup, null=True, on_delete=models.SET_NULL)
    entry = models.ForeignKey(Enrollment, null=True, on_delete=models.SET_NULL)
    category = models.CharField(max_length=8, choices=FILE_CATEGORIES)
    exam = models.CharField(max_length=8, default="final")
    evidence_code = models.CharField(max_length=10, blank=True)
    title = models.CharField(max_length=120, blank=True)
    filename = models.CharField(max_length=120)
    stored = models.FileField(upload_to="dosyalar/%Y")
    size = models.PositiveBigIntegerField()
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]


class MiakDossier(models.Model):
    """Ders dosyası (EK 3) metin alanları, evidence.FIELDS anahtarlarıyla."""
    course = models.OneToOneField(Course, primary_key=True, related_name="dossier", on_delete=models.CASCADE)
    fields = models.JSONField(default=dict)


class MiakChoice(models.Model):
    """Hocanın gerekçeli örnek seçimi; yoksa evidence.suggest kendiliğinden seçer."""
    group = models.ForeignKey(StudioGroup, related_name="miak_choices", on_delete=models.CASCADE)
    exam = models.CharField(max_length=8)
    slot = models.CharField(max_length=8)
    entry = models.ForeignKey(Enrollment, on_delete=models.CASCADE)
    reason = models.CharField(max_length=300)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "exam", "slot"], name="unique_miak_choice")]


class Showcase(models.Model):
    """Flask showcase: proje başına tek satır; sergi ve bülten seçimi bağımsız."""
    entry = models.OneToOneField(Enrollment, primary_key=True, related_name="showcase", on_delete=models.CASCADE)
    token = models.CharField(max_length=32, unique=True)
    exhibit = models.BooleanField(default=False)
    exhibit_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, related_name="+", on_delete=models.SET_NULL)
    exhibit_at = models.DateTimeField(null=True)
    bulletin = models.BooleanField(default=False)
    bulletin_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, related_name="+", on_delete=models.SET_NULL)
    bulletin_at = models.DateTimeField(null=True)
    bulletin_order = models.PositiveIntegerField(default=0)
    cover = models.PositiveIntegerField(default=1)


class PreviewState(models.Model):
    """Final PDF'inin önizleme durumu: hazir ya da hata (sha256 güncel PDF'e eşit değilse yeniden üretilir)."""
    entry = models.OneToOneField(Enrollment, primary_key=True, related_name="preview_state", on_delete=models.CASCADE)
    sha256 = models.CharField(max_length=64)
    pages = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=8)
    error = models.CharField(max_length=300, blank=True)
    warning = models.CharField(max_length=500, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, related_name="+", on_delete=models.SET_NULL)
    at = models.DateTimeField(auto_now=True)


class Preview(models.Model):
    entry = models.ForeignKey(Enrollment, related_name="previews", on_delete=models.CASCADE)
    sha256 = models.CharField(max_length=64)
    page = models.PositiveIntegerField()
    size = models.CharField(max_length=1)
    stored = models.CharField(max_length=200)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    bytes = models.PositiveIntegerField()
    at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["entry", "sha256", "page", "size"], name="unique_preview")]


class Exhibition(models.Model):
    STATUS = {"taslak": "Taslak", "yayinda": "Yayında", "kaldirildi": "Yayından kaldırıldı"}
    term_key = models.CharField(max_length=80, primary_key=True)
    term = models.CharField(max_length=60)
    status = models.CharField(max_length=10, choices=STATUS)
    published_at = models.DateTimeField()
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, related_name="+", on_delete=models.SET_NULL)
    updated_at = models.DateTimeField()
    confirmation = models.CharField(max_length=300)


class ExhibitionItem(models.Model):
    """Yayın anındaki seçkinin anlık görüntüsü."""
    term_key = models.CharField(max_length=80)
    entry = models.ForeignKey(Enrollment, related_name="+", on_delete=models.CASCADE)
    position = models.PositiveIntegerField()
    cover = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    pages = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["term_key", "entry"], name="unique_exhibition_item")]
