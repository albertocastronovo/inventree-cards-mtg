"""Input serializers for the plugin API."""

from rest_framework import serializers
from stock.models import StockLocation

from . import constants as C

CONDITION_CODES = [code for code, _ in C.CONDITIONS]
LANGUAGE_CODES = [code for code, _ in C.LANGUAGES]


class LocationField(serializers.PrimaryKeyRelatedField):
    """A (non structural) stock location."""

    def __init__(self, **kwargs):
        """Select from all stock locations."""
        super().__init__(queryset=StockLocation.objects.all(), **kwargs)

    def to_internal_value(self, data):
        """Reject structural locations."""
        location = super().to_internal_value(data)

        if location.structural:
            raise serializers.ValidationError(
                f"'{location.name}' is a structural location: stock cannot be placed in it"
            )

        return location


class RegisterCardSerializer(serializers.Serializer):
    """Register copies of a card printing."""

    scryfall_id = serializers.UUIDField()
    finish = serializers.ChoiceField(choices=list(C.FINISHES.keys()), default=C.FINISH_NONFOIL)
    quantity = serializers.IntegerField(min_value=1, max_value=10000, default=1)
    location = LocationField()
    condition = serializers.ChoiceField(choices=CONDITION_CODES, required=False)
    language = serializers.ChoiceField(choices=LANGUAGE_CODES, required=False)
    purchase_price = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=0, required=False, allow_null=True
    )
    notes = serializers.CharField(max_length=250, required=False, allow_blank=True)


class RegisterSealedSerializer(serializers.Serializer):
    """Register copies of a sealed product."""

    id_product = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=10000, default=1)
    location = LocationField()
    purchase_price = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=0, required=False, allow_null=True
    )
    notes = serializers.CharField(max_length=250, required=False, allow_blank=True)


class MoveItemSerializer(serializers.Serializer):
    """One stock item to move."""

    pk = serializers.IntegerField(min_value=1)
    quantity = serializers.DecimalField(max_digits=15, decimal_places=5, min_value=0)


class MoveSerializer(serializers.Serializer):
    """Move stock items to a location."""

    items = MoveItemSerializer(many=True, allow_empty=False, max_length=2000)
    location = LocationField()
    notes = serializers.CharField(max_length=250, required=False, allow_blank=True)
    merge = serializers.BooleanField(required=False, allow_null=True, default=None)


class RefreshSerializer(serializers.Serializer):
    """Options for a price refresh."""

    force = serializers.BooleanField(required=False, default=False)
