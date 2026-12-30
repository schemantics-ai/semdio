// Headless QCAD probe for the synthetic Semdio tank fixture.
include("scripts/library.js");
include("scripts/Tools/arguments.js");

function main() {
    var files = args.slice(-3);
    var doc = new RDocument(new RMemoryStorage(), new RSpatialIndexSimple());
    var di = new RDocumentInterface(doc);
    if (di.importFile(files[0]) !== RDocumentInterface.IoErrorNoError) {
        throw new Error("Cannot open the source DXF");
    }
    var format = "R27 (2013) DXF";
    di.exportFile(files[1], format);
    var ids = doc.queryAllEntities();
    var operation = new RModifyObjectsOperation();
    var count = 0;
    for (var i = 0; i < ids.length; ++i) {
        var ref = doc.queryEntity(ids[i]);
        if (!isBlockReferenceEntity(ref)) {
            continue;
        }
        var p = ref.getPosition();
        if (p.x === 100 && p.y === -100) {
            ref.move(new RVector(14, -8));
            operation.addObject(ref, false);
            ++count;
        }
    }
    if (count !== 1) {
        throw new Error("Expected exactly one tank");
    }
    di.applyOperation(operation);
    di.exportFile(files[2], format);
}
main();
