"""The queries the search of yade_query_doc is measured with. Add to them at any time.

One entry: add(query, want, source=None, kind=..., note="")

- query: what an agent passes as `query`: keywords or a name, not a sentence.
- want: the paths that answer it; any one of them counts. A plain string is the
  end of a browse path: "FrictMat" is material.ElastMat.FrictMat, "utils.sphere"
  is module.utils.sphere, "Motion integration/Numerical damping" a section of
  the manual. "re:..." is a regular expression searched in the path. NONE means
  the search must return nothing.
- source: None searches every tree, as the tool does when source is omitted.
- kind: "typical/<area>" for everyday lookups, "edge/<what>" for boundary cases.
- note: why the entry is there, when the query does not say.

What a query should find is a judgement, and the numbers of run.py are only as
good as these. tests/test_search_eval.py checks that every plain `want` names a
path the corpus has.
"""

NONE = "<nothing>"
QUERIES: list[dict] = []


def add(query, want, source=None, kind="", note=""):
    want = [want] if isinstance(want, str) else list(want)
    QUERIES.append({"query": query, "want": want, "source": source, "kind": kind, "note": note})


# --- typical: building a scene ------------------------------------------------
K = "typical/scene"
add("friction material", "FrictMat", kind=K)
add("elastic material young poisson", ["material.ElastMat", "FrictMat"], kind=K)
add("sphere", ["shape.Sphere", "utils.sphere"], kind=K)
add("create sphere body", "utils.sphere", kind=K)
add("facet", ["shape.Facet", "utils.facet"], kind=K)
add("wall", ["shape.Wall", "utils.wall"], kind=K)
add("aabb walls", "utils.aabbWalls", kind=K)
add("facet box", "geom.facetBox", kind=K)
add("random dense packing", "pack.randomDensePack", kind=K)
add("sphere cloud", "pack.SpherePack", kind=K, note="makeCloud is a method of SpherePack")
add("regular hexagonal packing", "pack.regularHexa", kind=K)
add("clump", ["shape.Clump", "Adding particles/Clumping particles together"], kind=K)
add("import stl", "ymport.stl", kind=K)
add("gmsh mesh", "ymport.gmsh", kind=K)
add("polyhedra", ["shape.Polyhedra", "module.polyhedra_utils", "polyhedra_utils.polyhedra"], kind=K)
add("level set shape", "shape.LevelSet", kind=K)
add("pfacet", ["shape.PFacet", "gridpfacet.pfacet", "module.gridpfacet"], kind=K)
add("particle size distribution", ["utils.psd", "pack.SpherePack"], kind=K)
add("periodic cell", ["body.Cell", "formulation/Periodic boundary conditions"], kind=K)

# --- typical: engines and the simulation loop ---------------------------------
K = "typical/engine"
add("newton integrator damping", "NewtonIntegrator", kind=K)
add("gravity", ["NewtonIntegrator", "FieldApplier.GravityEngine"], kind=K)
add("collider", ["Collider.InsertionSortCollider", "GlobalEngine.Collider"], kind=K)
add("interaction loop", "InteractionLoop", kind=K)
add(
    "timestep",
    ["GlobalStiffnessTimeStepper", "utils.PWaveTimeStep", "Stability considerations/Critical timestep"],
    kind=K,
)
add(
    "critical timestep",
    ["utils.PWaveTimeStep", "Stability considerations/Critical timestep", "GlobalStiffnessTimeStepper"],
    kind=K,
)
add("PyRunner", "PyRunner", kind=K)
add("call python periodically", "PyRunner", kind=K)
add("translation engine", "KinematicEngine.TranslationEngine", kind=K)
add("rotation engine", "KinematicEngine.RotationEngine", kind=K)
add("apply force", ["PartialEngine.ForceEngine", "ForceContainer"], kind=K)
add("triaxial stress", "TriaxialStressController", kind=K)
add("periodic triaxial", "PeriTriaxController", kind=K)
add("uniaxial strain", "UniaxialStrainer", kind=K)

# --- typical: contact models ---------------------------------------------------
K = "typical/contact"
add("hertz mindlin", ["Law2_ScGeom_MindlinPhys_Mindlin", "Ip2_FrictMat_FrictMat_MindlinPhys"], kind=K)
add("cundall strack", "Law2_ScGeom_FrictPhys_CundallStrack", kind=K)
add(
    "cohesive friction",
    ["FrictMat.CohFrictMat", "Law2_ScGeom6D_CohFrictPhys_CohesionMoment", "Ip2_CohFrictMat_CohFrictMat_CohFrictPhys"],
    kind=K,
)
add("capillary", ["Law2_ScGeom_CapillaryPhys_Capillarity", "CapillarityEngine"], kind=K)
add("concrete", ["CpmMat", "Functors choice/Concrete model"], kind=K)
add("viscoelastic", "FrictMat.ViscElMat", kind=K)
add("lubrication", ["Law2_ScGeom_ImplicitLubricationPhys", "Ip2_FrictMat_FrictMat_LubricationPhys"], kind=K)
add("jointed rock", "JCFpmMat", kind=K)
add("functors choice", "Base engines/Functors choice", kind=K)
add("sphere sphere contact geometry", ["IGeomFunctor.Ig2_Sphere_Sphere_ScGeom", "GenericSpheresContact.ScGeom"], kind=K)

# --- typical: monitoring and output --------------------------------------------
K = "typical/monitor"
add("unbalanced force", "utils.unbalancedForce", kind=K)
add("kinetic energy", "utils.kineticEnergy", kind=K)
add("stress tensor", ["utils.getStress", "utils.bodyStressTensors"], kind=K)
add("porosity", ["utils.porosity", "utils.voxelPorosity"], kind=K)
add("coordination number", "utils.avgNumInteractions", kind=K)
add("fabric tensor", "utils.fabricTensor", kind=K)
add("sum forces", "utils.sumForces", kind=K)
add("plot data", ["plot.addData", "plot.plots", "module.plot"], kind=K)
add("vtk", ["PeriodicEngine.VTKRecorder", "export.VTKExporter"], kind=K)
add("snapshot", "SnapshotEngine", kind=K)
add("energy", ["body.EnergyTracker", "runtime.Omega"], kind=K, note="O.trackEnergy, O.energy")
add("save load", ["runtime.Omega", "Getting started/Saving and loading"], kind=K)
add(
    "batch parameters table",
    ["utils.readParamsFromTable", "Controlling simulation/Batch queuing and execution (yade-batch)"],
    kind=K,
)
add("export text", "export.text", kind=K)
add("timing", ["timing.stats", "module.timing"], kind=K)
add("erase body", "runtime.BodyContainer", kind=K)

# --- typical: one tree only ------------------------------------------------------
K = "typical/manual"
add("numerical damping", "Motion integration/Numerical damping", source="manual", kind=K)
add("periodic boundary", "formulation/Periodic boundary conditions", source="manual", kind=K)
add("mpi", "re:^mpy", source="manual", kind=K)
add("plot labels", "Plotting variables/Controlling text labels", source="manual", kind=K)
add("high precision", "re:^HighPrecisionReal", source="manual", kind=K)
add("openfoam coupling", "re:^FoamCoupling", source="manual", kind=K)
K = "typical/examples"
add("triaxial", "re:triax", source="examples", kind=K)
add("gts horse", "gts-horse/gts-horse.py", source="examples", kind=K)
add("PFacet", "re:^pfacet/", source="examples", kind=K, note="one name: the scripts that use it")
add("TriaxialStressController", "re:triax", source="examples", kind=K)
add(
    "periodic shear",
    ["PeriodicBoundaries/periodic-simple-shear.py", "PeriodicBoundaries/periodic-shear.py"],
    source="examples",
    kind=K,
)
add("bulldozer", "bulldozer/bulldozer.py", source="examples", kind=K)
add("capillary bridge", "capillaryLaplaceYoung/capillaryBridge.py", kind=K, note="no source: an example among classes")

# --- edge: letter case and compound names -------------------------------------------
K = "edge/case"
add("frictmat", "FrictMat", kind=K)
add("FRICTMAT", "FrictMat", kind=K)
add("newtonintegrator", "NewtonIntegrator", kind=K)
K = "edge/compound"
add("random dense pack", "pack.randomDensePack", kind=K, note="words of a camelCase name")
add("randomdensepack", "pack.randomDensePack", kind=K)
add("insertion sort collider", "Collider.InsertionSortCollider", kind=K)
add("global stiffness time stepper", "GlobalStiffnessTimeStepper", kind=K)

# --- edge: plural and singular ---------------------------------------------------------
K = "edge/plural"
add("spheres", ["shape.Sphere", "utils.sphere"], kind=K)
add("interactions", ["body.Interaction", "runtime.InteractionContainer"], kind=K)
add("facet vertices", "shape.Facet", kind=K)
add("polyhedron", ["shape.Polyhedra", "module.polyhedra_utils", "polyhedra_utils.polyhedra"], kind=K)

# --- edge: YADE's abbreviations spelled out ---------------------------------------------
K = "edge/abbreviation"
add("cohesive frictional material", "FrictMat.CohFrictMat", kind=K)
add("friction physics", "NormShearPhys.FrictPhys", kind=K)
add("viscous elastic material", "FrictMat.ViscElMat", kind=K)

# --- edge: dotted names, as written in scripts ---------------------------------------------
K = "edge/dotted"
add("utils.sphere", "utils.sphere", kind=K)
add("pack.randomDensePack", "pack.randomDensePack", kind=K)
add("yade.utils.sphere", "utils.sphere", kind=K)
add("O.bodies", ["runtime.BodyContainer", "runtime.Omega"], kind=K)
add("O.dt", "runtime.Omega", kind=K)
add("O.forces.addF", "runtime.ForceContainer", kind=K)
add("plot.plots", "plot.plots", kind=K)
add("plot.live", "plot.live", kind=K, note="module variable")

# --- edge: functor names ---------------------------------------------------------------------
K = "edge/functor"
add("Ig2_Sphere_Sphere_ScGeom", "IGeomFunctor.Ig2_Sphere_Sphere_ScGeom", kind=K)
add("ig2 sphere sphere scgeom", "IGeomFunctor.Ig2_Sphere_Sphere_ScGeom", kind=K)
add("Law2 ScGeom FrictPhys", "Law2_ScGeom_FrictPhys_CundallStrack", kind=K)
add("Ip2 FrictMat FrictMat", "IPhysFunctor.Ip2_FrictMat_FrictMat_FrictPhys", kind=K)
add("Bo1 sphere", "Bo1_Sphere_Aabb", kind=K)

# --- edge: the name of an attribute or method ----------------------------------------------------
K = "edge/member"
add("frictionAngle", "FrictMat", kind=K)
add("blockedDOFs", "state.State", kind=K)
add("addF", "runtime.ForceContainer", kind=K)
add("appendClumped", "runtime.BodyContainer", kind=K)
add("setCohesion", "Ip2_CohFrictMat_CohFrictMat_CohFrictPhys", kind=K)
add("velGrad", "body.Cell", kind=K)
add("glutSlices", "GlShapeFunctor.Gl1_Sphere", kind=K, note="static attribute")
add("iterPeriod", ["GlobalEngine.PeriodicEngine", "PyRunner"], kind=K)

# --- edge: one name, several documents -----------------------------------------------------------
K = "edge/duplicate"
add("plot", "module.plot", kind=K, note="module, plot.plot and post2d.plot")
add("text", ["export.text", "ymport.text"], kind=K)
add("box", ["shape.Box", "utils.box"], kind=K)

# --- edge: the user's word is not the documentation's word ---------------------------------------
K = "edge/vocabulary"
add("ball", ["shape.Sphere", "utils.sphere"], kind=K, note="PFC's word for a sphere")
add("contact", ["body.Interaction", "runtime.InteractionContainer"], kind=K, note="YADE says interaction")
add(
    "bond",
    ["FrictMat.CohFrictMat", "Law2_ScGeom6D_CohFrictPhys_CohesionMoment", "Ip2_CohFrictMat_CohFrictMat_CohFrictPhys"],
    kind=K,
    note="YADE says cohesion",
)
add(
    "time step",
    ["GlobalStiffnessTimeStepper", "utils.PWaveTimeStep", "Stability considerations/Critical timestep"],
    kind=K,
    note="two words",
)
add(
    "rolling resistance",
    ["FrictMat.CohFrictMat", "Law2_ScGeom6D_CohFrictPhys_CohesionMoment", "Ip2_CohFrictMat_CohFrictMat_CohFrictPhys"],
    kind=K,
)
add("restitution coefficient", "FrictMat.ViscElMat", kind=K)
add("local damping", "NewtonIntegrator", kind=K, note="PFC's word for NewtonIntegrator.damping")
add("fix particle", ["state.State", "utils.sphere"], kind=K, note="blockedDOFs, fixed=True")
add("history", ["plot.addData", "plot.plots", "module.plot"], kind=K, note="PFC's word for recorded variables")

# --- edge: misspelt ----------------------------------------------------------------------------------
K = "edge/typo"
add("frictmatt", "FrictMat", kind=K)
add("randomDensPack", "pack.randomDensePack", kind=K)
add("newton intergrator", "NewtonIntegrator", kind=K)
add("triaxal stress", "TriaxialStressController", kind=K)

# --- edge: punctuation, stop words, numbers ---------------------------------------------------------
K = "edge/punctuation"
add("hertz-mindlin", ["Law2_ScGeom_MindlinPhys_Mindlin", "Ip2_FrictMat_FrictMat_MindlinPhys"], kind=K)
add("sphere, facet", ["shape.Sphere", "shape.Facet", "utils.sphere", "utils.facet"], kind=K)
add("cundall & strack", "Law2_ScGeom_FrictPhys_CundallStrack", kind=K)
K = "edge/phrase"
add(
    "how to apply gravity",
    ["NewtonIntegrator", "FieldApplier.GravityEngine"],
    kind=K,
    note="a short question, stop words dropped",
)
add(
    "what is the critical timestep",
    ["utils.PWaveTimeStep", "Stability considerations/Critical timestep", "GlobalStiffnessTimeStepper"],
    kind=K,
)
K = "edge/number"
add("6D", "ScGeom.ScGeom6D", kind=K)
add("post2d", "module.post2d", kind=K)
add("peri3d", "Peri3dController", kind=K)

# --- edge: across the trees ---------------------------------------------------------------------------
K = "edge/cross-source"
add("plot labels", "plot.labels", kind=K, note="the variable among nine manual sections")
add("numerical damping", ["NewtonIntegrator", "Motion integration/Numerical damping"], kind=K)
add("randomDensePack", "re:\\.py$", source="examples", kind=K, note="one name in examples: scripts first")

# --- edge: nothing to find -------------------------------------------------------------------------------
K = "edge/none"
add("zzzxqj", NONE, kind=K)
add("摩擦 材料", NONE, kind=K, note="a query in Chinese: the corpus is English, so nothing and the hint, not a guess")
