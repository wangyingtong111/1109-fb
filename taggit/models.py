from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, models, router, transaction
from django.utils.text import slugify
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

try:
    from unidecode import unidecode

    unidecode_installed = True
except ImportError:
    unidecode_installed = False


def slugify_unicode_stripping_prep(tag):
    """
    This handles stripping via unidecode if it's installed,
    otherwise is a no-op
    """
    if unidecode_installed:
        return unidecode(tag)
    else:
        return tag


class NaturalKeyManager(models.Manager):
    def get_by_natural_key(self, *args):
        if len(args) != len(self.model.natural_key_fields):
            raise ValueError(
                "Number of arguments does not match number of natural key fields."
            )
        lookup_kwargs = dict(zip(self.model.natural_key_fields, args))
        return self.get(**lookup_kwargs)


class NaturalKeyModel(models.Model):
    def natural_key(self):
        return [getattr(self, field) for field in self.natural_key_fields]

    class Meta:
        abstract = True


class TagBase(NaturalKeyModel):
    name = models.CharField(
        verbose_name=pgettext_lazy("A tag name", "name"), unique=True, max_length=100
    )
    slug = models.SlugField(
        verbose_name=pgettext_lazy("A tag slug", "slug"),
        unique=True,
        max_length=100,
        allow_unicode=True,
    )

    natural_key_fields = ["name"]
    objects = NaturalKeyManager()

    def __str__(self):
        return self.name

    def __gt__(self, other):
        return self.name.lower() > other.name.lower()

    def __lt__(self, other):
        return self.name.lower() < other.name.lower()

    class Meta:
        abstract = True

    def _slug_max_length(self):
        return self._meta.get_field("slug").max_length

    def _fit_slug(self, slug):
        max_length = self._slug_max_length()
        if max_length is None:
            return slug
        return slug[:max_length]

    def _slug_with_index(self, i):
        max_length = self._slug_max_length()
        slug = self.slugify(self.name, i)
        if max_length is None or len(slug) <= max_length:
            return slug

        base_slug = self.slugify(self.name)
        if slug.startswith(base_slug) and slug != base_slug:
            suffix = slug[len(base_slug) :]
        else:
            suffix = "_%d" % i

        return base_slug[: max(0, max_length - len(suffix))] + suffix[-max_length:]

    def _unique_constraints(self):
        constraints = []
        for field in self._meta.concrete_fields:
            if field.unique:
                constraints.append((field.name,))
        constraints.extend(tuple(fields) for fields in self._meta.unique_together)
        for constraint in self._meta.constraints:
            if (
                isinstance(constraint, models.UniqueConstraint)
                and not constraint.condition
                and not constraint.contains_expressions
            ):
                constraints.append(tuple(constraint.fields))
        return list(dict.fromkeys(constraints))

    def _constraint_matches(self, fields, using, slug=None):
        lookup = {}
        for field_name in fields:
            value = slug if field_name == "slug" and slug is not None else getattr(
                self, field_name, None
            )
            if value is None:
                return False
            lookup[field_name] = value
        return type(self)._default_manager.using(using).filter(**lookup).exists()

    def _slug_is_taken(self, slug, using):
        for fields in self._unique_constraints():
            if "slug" in fields and self._constraint_matches(fields, using, slug=slug):
                return True
        return False

    def _is_slug_conflict(self, using):
        constraints = self._unique_constraints()
        for fields in constraints:
            if "slug" not in fields and self._constraint_matches(fields, using):
                return False
        for fields in constraints:
            if "slug" in fields and self._constraint_matches(fields, using):
                return True
        return type(self)._default_manager.using(using).filter(slug=self.slug).exists()

    def save(self, *args, **kwargs):
        if self._state.adding and not self.slug:
            self.slug = self._fit_slug(self.slugify(self.name))
            using = kwargs.get("using") or router.db_for_write(
                type(self), instance=self
            )
            # Make sure we write to the same db for all attempted writes,
            # with a multi-master setup, theoretically we could try to
            # write and rollback on different DBs
            kwargs["using"] = using
            # Be opportunistic and try to save the tag, this should work for
            # most cases ;)
            i = 0
            while True:
                try:
                    with transaction.atomic(using=using):
                        return super().save(*args, **kwargs)
                except IntegrityError:
                    if not self._is_slug_conflict(using):
                        raise

                    # A concurrent writer may have taken the candidate between
                    # selecting it and inserting it.  The savepoint above keeps
                    # the outer transaction usable so we can try the next one.
                    i += 1
                    while True:
                        self.slug = self._slug_with_index(i)
                        if not self._slug_is_taken(self.slug, using):
                            break
                        i += 1
        else:
            return super().save(*args, **kwargs)

    def slugify(self, tag, i=None):
        if getattr(settings, "TAGGIT_STRIP_UNICODE_WHEN_SLUGIFYING", False):
            slug = slugify(slugify_unicode_stripping_prep(tag))
        else:
            slug = slugify(tag, allow_unicode=True)
        max_length = self._slug_max_length()
        if max_length is None:
            if i is not None:
                slug += "_%d" % i
            return slug
        if i is None:
            return slug[:max_length]
        suffix = "_%d" % i
        return slug[: max(0, max_length - len(suffix))] + suffix[-max_length:]


class TagQuerySet(models.QuerySet):

    def orphaned(self):
        return self.filter(taggit_taggeditem_items=None)


class Tag(TagBase):

    objects = NaturalKeyManager.from_queryset(TagQuerySet)()

    class Meta:
        verbose_name = _("tag")
        verbose_name_plural = _("tags")
        app_label = "taggit"


class ItemBase(NaturalKeyModel):
    def __str__(self):
        return gettext("%(object)s tagged with %(tag)s") % {
            "object": self.content_object,
            "tag": self.tag,
        }

    objects = NaturalKeyManager()

    class Meta:
        verbose_name = _("tagged item")
        verbose_name_plural = _("tagged items")
        abstract = True

    @classmethod
    def tag_model(cls):
        field = cls._meta.get_field("tag")
        return field.remote_field.model

    @classmethod
    def tag_relname(cls):
        field = cls._meta.get_field("tag")
        return field.remote_field.related_name

    @classmethod
    def lookup_kwargs(cls, instance):
        return {"content_object": instance}

    @classmethod
    def tags_for(cls, model, instance=None, **extra_filters):
        kwargs = extra_filters or {}
        if instance is not None:
            kwargs.update({"%s__content_object" % cls.tag_relname(): instance})
            return cls.tag_model().objects.filter(**kwargs)
        kwargs.update({"%s__content_object__isnull" % cls.tag_relname(): False})
        return cls.tag_model().objects.filter(**kwargs).distinct()


class TaggedItemBase(ItemBase):
    tag = models.ForeignKey(
        Tag, related_name="%(app_label)s_%(class)s_items", on_delete=models.CASCADE
    )

    class Meta:
        abstract = True


class CommonGenericTaggedItemBase(ItemBase):
    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        verbose_name=_("content type"),
        related_name="%(app_label)s_%(class)s_tagged_items",
    )
    content_object = GenericForeignKey()

    class Meta:
        abstract = True

    @classmethod
    def lookup_kwargs(cls, instance):
        return {
            "object_id": instance.pk,
            "content_type": ContentType.objects.get_for_model(instance),
        }

    @classmethod
    def tags_for(cls, model, instance=None, **extra_filters):
        tag_relname = cls.tag_relname()
        model = model._meta.concrete_model
        kwargs = {
            "%s__content_type__app_label" % tag_relname: model._meta.app_label,
            "%s__content_type__model" % tag_relname: model._meta.model_name,
        }
        if instance is not None:
            kwargs["%s__object_id" % tag_relname] = instance.pk
        if extra_filters:
            kwargs.update(extra_filters)
        return cls.tag_model().objects.filter(**kwargs).distinct()


class GenericTaggedItemBase(CommonGenericTaggedItemBase):
    object_id = models.IntegerField(verbose_name=_("object ID"), db_index=True)
    natural_key_fields = ["object_id"]

    class Meta:
        abstract = True


class GenericUUIDTaggedItemBase(CommonGenericTaggedItemBase):
    object_id = models.UUIDField(verbose_name=_("object ID"), db_index=True)
    natural_key_fields = ["object_id"]

    class Meta:
        abstract = True


class TaggedItem(GenericTaggedItemBase, TaggedItemBase):
    class Meta:
        app_label = "taggit"
        indexes = [
            models.Index(
                fields=["content_type", "object_id"],
            )
        ]

        constraints = [
            models.UniqueConstraint(
                fields=("content_type", "object_id", "tag"),
                name="taggit_taggeditem_content_type_id_object_id_tag_id_4bb97a8e_uniq",
            )
        ]
