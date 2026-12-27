"use strict";
(()=>{
 const original=I.magIllustration;
 Object.assign(I,{magIllustration:["ARCHIVAL PHOTOGRAPH · 6 NOV 2023","FOTO ARKIB · 6 NOV 2023"],photoCredit:["Photograph: Khairil Yusof (Kaerumy), CC BY 4.0, 2023","Foto: Khairil Yusof (Kaerumy), CC BY 4.0, 2023"],photoSource:["Source ↗","Sumber ↗"],photoLicense:["Licence ↗","Lesen ↗"],photoCaution:["Archival photograph, not current operating conditions.","Foto arkib, bukan keadaan operasi semasa."]});
 const photo=$("archival-rail-photo");
 function fallback(){I.magIllustration=original;$("rail-photo-credit").hidden=true;photo.removeAttribute("id");photo.width=900;photo.height=530;photo.src="/magazine-assets/station.svg";translate()}
 photo.addEventListener("error",fallback,{once:true});if(photo.complete&&!photo.naturalWidth)fallback();else translate()
})();
