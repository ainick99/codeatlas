import models
from models import Base as ModelBase
from services import helpers
from dataclasses import dataclass


def utility():
    return 1


@dataclass
class Item(ModelBase, models.Mixin):
    def save(self):
        self.validate()
        utility()
        helpers.log("saved")
        models.Registry.add(self)
        print("done")

    def validate(self):
        return True

    @staticmethod
    def build():
        return Item()


def run():
    item = Item.build()
    item.save()

    def local():
        return utility()

    return local()
