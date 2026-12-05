pragma Singleton
import QtQuick
import "../../"

HoverMenuController {
    id: controller

    property var activeItem: null
    property real barSpanStart: 0
    property real barSpanEnd: 0

    function itemEntered(item, scr, posX, posY, isRight, isBottom, isSide, spanStart, spanEnd) {
        hoveredItems++;
        cancelHide();
        show(item, scr, posX, posY, isRight, isBottom, isSide, spanStart, spanEnd);
    }

    function show(item, scr, posX, posY, isRight, isBottom, isSide, spanStart, spanEnd) {
        controller.barSpanStart = spanStart !== undefined ? spanStart : 0;
        controller.barSpanEnd = spanEnd !== undefined ? spanEnd : 0;
        place(scr, posX, posY, isRight, isBottom, isSide);
        controller.activeItem = item;
        controller.isVisible = true;
    }

    function hide() {
        resetHover();
        controller.activeItem = null;
        controller.isVisible = false;
    }

    function toggle(item, scr, posX, posY, isRight, isBottom, isSide, spanStart, spanEnd) {
        if (controller.isVisible && controller.activeItem === item) {
            controller.hide();
        } else {
            controller.show(item, scr, posX, posY, isRight, isBottom, isSide, spanStart, spanEnd);
        }
    }
}
